"""Session-local speaker numbers for completed 16 kHz mono speech segments.

Each segment receives at most one label. This is speaker attribution for
successive turns, not separation of two voices talking over one another.
Model and feature recipe are documented in speaker_assets/NOTICE.md.
"""

import hashlib
import logging
from pathlib import Path

import numpy as np

log = logging.getLogger("YumeMita.Speaker")
MODEL_PATH = (
    Path(__file__).resolve().parent / "speaker_assets" / "wespeaker_en_voxceleb_resnet34_LM.onnx"
)
MODEL_SHA256 = "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b"
SAMPLE_RATE = 16_000
MAX_SPEAKERS = 8


def _speech_window(audio):
    """Trim VAD padding and bound CPU work to 3.2 seconds per turn."""
    frame = SAMPLE_RATE // 50  # 20 ms
    wav = np.asarray(audio, dtype=np.float32)
    if wav.ndim != 1 or wav.size < 40 * frame or not np.isfinite(wav).all():
        return None
    blocks = wav[: wav.size // frame * frame].reshape(-1, frame)
    power = np.mean(blocks * blocks, axis=1)
    voiced = power > max(1e-8, power.max() * 1e-4)
    indices = np.flatnonzero(voiced)
    if indices.size < 40:
        return None
    middle = (indices[0] + indices[-1] + 1) // 2
    start, stop = max(indices[0], middle - 80), min(indices[-1] + 1, middle + 80)
    if voiced[start:stop].sum() < 40:
        return None
    return wav[start * frame : stop * frame]


def load_cpu_model(path, sha256, threads=1):
    """Verify a bundled ONNX model and avoid retaining large activation buffers."""
    import onnxruntime as ort

    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != sha256:
        raise ValueError(f"{path.name} checksum mismatch")

    options = ort.SessionOptions()
    options.inter_op_num_threads = 1
    options.intra_op_num_threads = threads
    options.enable_cpu_mem_arena = False
    options.enable_mem_pattern = False
    return ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])


class _WeSpeaker:
    def __init__(self):
        # Optional imports must not load any inference libraries on UI startup.
        import kaldi_native_fbank as knf

        self.session = load_cpu_model(MODEL_PATH, MODEL_SHA256)
        # Match WeSpeaker's infer_onnx.py Kaldi settings and utterance CMN.
        self.knf = knf
        self.options = knf.FbankOptions()
        self.options.frame_opts.dither = 0
        self.options.frame_opts.window_type = "hamming"
        self.options.mel_opts.num_bins = 80

    def __call__(self, wav):
        fbank = self.knf.OnlineFbank(self.options)
        fbank.accept_waveform(SAMPLE_RATE, wav * 32768.0)
        fbank.input_finished()
        features = np.stack([fbank.get_frame(i) for i in range(fbank.num_frames_ready)])
        features -= features.mean(axis=0)
        return self.session.run(["embs"], {"feats": features[None]})[0][0]


class SpeakerTracker:
    """Use one tracker per ASR stream, called serially on the worker thread.

    On a missing or damaged model, continue ASR without speakers. Voice
    profiles are small, bounded in number and never written to disk.
    """

    def __init__(self):
        self._embed = None
        self._disabled = False
        self._profiles = []

    def reset(self):
        """Forget all voices at a session boundary, retaining loaded weights."""
        self._profiles.clear()

    def identify(self, audio: np.ndarray) -> int | None:
        """Return a one-based speaker number, or None when uncertain."""
        if self._disabled:
            return None
        wav = _speech_window(audio)
        if wav is None:
            return None
        try:
            if self._embed is None:
                self._embed = _WeSpeaker()
            vector = self._embed(wav)
        except Exception as exc:
            self._disabled = True
            self._embed = None
            self.reset()
            log.warning("说话人识别已停用，转写继续。请检查语音组件和 WeSpeaker 模型。%s", exc)
            return None

        norm = np.linalg.norm(vector)
        if not np.isfinite(norm) or norm < 1e-8:
            return None
        unit = vector / norm
        can_enroll = wav.size >= int(1.2 * SAMPLE_RATE)
        if self._profiles:
            # Cosine search as in sherpa-onnx SpeakerEmbeddingManager. Gaps
            # between the gates leave ambiguous/mixed turns unassigned.
            scores = np.asarray(self._profiles) @ unit
            best = int(scores.argmax())
            score = scores[best]
            if score >= 0.40:
                if len(scores) > 1 and score - np.partition(scores, -2)[-2] < 0.06:
                    return None
                if can_enroll and score >= 0.50:
                    merged = self._profiles[best] * 3 + unit
                    self._profiles[best] = merged / np.linalg.norm(merged)
                return best + 1
            if score > 0.32:
                return None
        if can_enroll and len(self._profiles) < MAX_SPEAKERS:
            self._profiles.append(unit)
            return len(self._profiles)
        return None
