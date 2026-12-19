"""Online decoding. PCM enters Kaldi exactly once, in 32 ms packets."""

import ctypes as c
import json
import os
import re
from collections import deque
from importlib.util import find_spec
from pathlib import Path

import numpy as np

from speech_guard import SIGNAL_FLOOR, has_audio_signal

MODELS = Path(__file__).resolve().parent.parent / "models"
RATE, PACKET = 16000, 512


class Model:
    """Share immutable C++ acoustic weights. Each audio lane owns a Decoder."""

    def __init__(self, language):
        if language not in ("ja", "zh", "en"):
            raise ValueError("不支持的识别语言")
        self.language = language
        self.handle = None
        self.lib = lib = c.CDLL(str(MODELS / "bin" / "libvosk.dll"))
        ptr = c.c_void_p
        for name, result, args in [
            ("set_log_level", None, [c.c_int]),
            ("model_new", ptr, [c.c_char_p]),
            ("model_free", None, [ptr]),
            ("recognizer_set_words", None, [ptr, c.c_int]),
            ("recognizer_new", ptr, [ptr, c.c_float]),
            ("recognizer_accept_waveform", c.c_int, [ptr, ptr, c.c_int]),
            ("recognizer_partial_result", c.c_char_p, [ptr]),
            ("recognizer_final_result", c.c_char_p, [ptr]),
            ("recognizer_free", None, [ptr]),
        ]:
            fn = getattr(lib, "vosk_" + name)
            fn.argtypes, fn.restype = args, result
        lib.vosk_set_log_level(-1)
        # The Windows wheel opens Kaldi files via narrow paths. A relative path
        # keeps non-ASCII parent directory names out of the C interface.
        folder = MODELS / language
        try:
            path = os.path.relpath(folder)
        except ValueError:
            path = str(folder)
        if (folder / "am" / "final.mdl").is_file():
            self.handle = lib.vosk_model_new(path.encode("utf-8"))
        if not self.handle:
            raise RuntimeError(f"无法载入 {language} 语音模型，请检查 models 文件夹是否完整。")

    def __del__(self):
        if getattr(self, "handle", None):
            self.lib.vosk_model_free(self.handle)


class Decoder:
    def __init__(self, model):
        self.model = model
        self.lib = model.lib
        self.handle = self.lib.vosk_recognizer_new(model.handle, RATE)
        if not self.handle:
            raise RuntimeError("无法初始化识别流")
        if self.model.language == "ja":
            self.lib.vosk_recognizer_set_words(self.handle, 1)

    def __del__(self):
        if getattr(self, "handle", None):
            self.lib.vosk_recognizer_free(self.handle)

    def feed(self, block):
        pcm = (np.clip(block, -1, 1) * 32767).astype("<i2").tobytes()
        if self.lib.vosk_recognizer_accept_waveform(self.handle, pcm, len(pcm)) < 0:
            raise RuntimeError("音频帧解码失败")

    def read(self, final=False):
        if final:
            result = self.lib.vosk_recognizer_final_result(self.handle)
        else:
            result = self.lib.vosk_recognizer_partial_result(self.handle)
        record = json.loads(result)
        text = record.get("text" if final else "partial", "").strip()
        if final and self.model.language == "ja" and record.get("result"):
            words = record["result"]
            text = "".join(
                ("、" if i and word["start"] - words[i - 1]["end"] >= 0.16 else "") + word["word"]
                for i, word in enumerate(words)
            )
        text = text.replace("[unk]", "")
        if self.model.language != "en":
            text = re.sub(r"(?<![a-zA-Z]) | (?![a-zA-Z])", "", text)
        return text.strip()


def vad_model():
    import onnxruntime as ort

    path = Path(find_spec("silero_vad").origin).parent / "data" / "silero_vad.onnx"
    opts = ort.SessionOptions()
    opts.inter_op_num_threads = opts.intra_op_num_threads = 1
    opts.enable_cpu_mem_arena = False
    return ort.InferenceSession(str(path), sess_options=opts, providers=["CPUExecutionProvider"])


class Voice:
    """Silero v5/v6 recurrent input contract, isolated for each source."""

    def __init__(self, session):
        self.model = session
        self.args = {
            "input": np.zeros((1, 576), np.float32),
            "state": np.zeros((2, 1, 128), np.float32),
            "sr": np.array(RATE, np.int64),
        }

    def __call__(self, block):
        window = self.args["input"]
        window[0, :64] = window[0, -64:]
        window[0, 64:] = block
        score, self.args["state"] = self.model.run(None, self.args)
        return float(score[0, 0]) if block.std() >= SIGNAL_FLOOR else 0.0


# 每个音频来源独享一条解码通道。这里的时长主要按 512 个样本（32 毫秒）一包换算。
class Lane:
    """Gate utterance starts, retaining 192 ms of pre-roll. Don't gate drafts."""

    def __init__(self, decoder, voice, emit, *, split=False, on_check=None):
        self.decoder, self.voice, self.emit = decoder, voice, emit
        self.on_check = on_check
        self.limit = 250 if split else (300 if on_check else 450)
        self.lead = deque(maxlen=6)
        self.frames = []
        self.peak = 0.0
        self.last = ""
        self.hits = self.quiet = 0

    def push(self, samples):
        if samples.shape != (PACKET,) or not np.isfinite(samples).all():
            samples = np.zeros(PACKET, np.float32)
        score = self.voice(samples)
        if not self.frames:
            self.lead.append(samples)
            self.hits = self.hits + 1 if score >= 0.48 else 0
            self.peak = max(self.peak, score) if self.hits else 0.0
            if self.hits < 2:
                return
            self.frames.extend(self.lead)
            self.lead.clear()
            self.decoder.feed(np.concatenate(self.frames))
        else:
            self.frames.append(samples)
            self.peak = max(self.peak, score)
            self.decoder.feed(samples)
            if score >= 0.36:
                self.hits += 1
        # 保留 Vosk 连续解码状态。每 384 ms 给校对线程一份短快照，
        # 校对较慢时用最新一份覆盖待处理项，主线程不等模型。
        if (
            self.on_check
            and self.hits >= 10
            and score >= 0.32
            and len(self.frames) >= 24
            and len(self.frames) % 12 == 0
        ):
            self.on_check(np.concatenate(self.frames))
        self.quiet = 0 if score >= 0.32 else self.quiet + 1
        n = len(self.frames)
        # 短促应答多留 160 ms 等后半句，连续发言沿用原来的低延迟断句。
        pause = 22 if self.hits < 20 else (12 if n > 120 else 17)
        if self.quiet >= pause or n >= self.limit:
            self.flush()
        elif n % 2 == 0 and self.hits >= 4:
            draft = self.decoder.read()
            if draft != self.last:
                self.emit(draft, None)
                self.last = draft

    def flush(self):
        if not self.frames:
            return
        result = self.decoder.read(True)
        audio = np.concatenate(self.frames)
        # 短应答保留至少两包连续人声和能量检测。没有初稿时只给高置信片段二次识别。
        audible = has_audio_signal(audio)
        brief = self.hits >= 2 and self.peak >= 0.80
        if brief and self.hits < 10 and audible:
            # 避免把持续单频提示音当成“嗯”。只检查短应答，保留频谱有变化的人声。
            power = np.abs(np.fft.rfft(audio * np.hanning(audio.size))) ** 2
            center = int(np.argmax(power))
            brief = power[max(0, center - 4) : center + 5].sum() < 0.92 * power.sum()
        if not audible or (self.hits < 4 and not brief):
            result = ""
        if result or (
            self.on_check and audible and (self.hits >= 10 or (brief and self.hits >= 3))
        ):
            self.emit(result, audio)
        elif self.last or self.on_check:
            # A discarded tone or empty endpoint must never trigger a second
            # recognizer. Withdraw any earlier draft and end the turn.
            self.emit("", np.empty(0, np.float32))
        self.last = ""
        self.hits = self.quiet = 0
        self.peak = 0.0
        self.frames.clear()
