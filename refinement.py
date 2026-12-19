"""把实时结果和第二路校对合并。慢任务只能修订自己的那一行。"""

from dataclasses import dataclass
from difflib import SequenceMatcher
from os.path import commonprefix
from queue import Empty, Full, Queue
from threading import Event, Lock, Thread

from recognition import Decoder
from speech_guard import SpeechGuard


def restore_pauses(online, corrected):
    """只有两次识别在停顿两边都能对齐时，才移入词级时间戳产生的顿号。"""
    if "、" not in online or not corrected or "、" in corrected:
        return corrected
    plain = online.replace("、", "")
    positions = {len(online[:i].replace("、", "")) for i, c in enumerate(online) if c == "、"}
    inserts = set()
    for a, b, length in SequenceMatcher(
        None, plain, corrected, autojunk=False
    ).get_matching_blocks():
        for pos in positions:
            if a < pos < a + length and length >= 3:
                inserts.add(b + pos - a)
    return "".join(("、" if i in inserts else "") + ch for i, ch in enumerate(corrected))


@dataclass
class Agreement:
    """借鉴 Whisper-Streaming 的 LocalAgreement，比较相邻假设，不逐字猜结尾。"""

    online: str = ""
    neural: str = ""
    shown: str = ""

    def accept(self, text, *, neural=False):
        if not text:
            return ""
        if neural:
            # 两个独立模型一致的开头也可以提前确认，优先采用连续两次复核一致的文字。
            strong = commonprefix([self.neural, text])
            agreed = commonprefix([self.online, text])
            self.neural = text
            candidate = max((strong, agreed), key=len)
        else:
            previous, self.online = self.online, text
            candidate = commonprefix([self.neural or previous, text])
        candidate = candidate.strip()
        # 结果修正时，只向前推进，不因模型短暂收回一个词而清空屏幕。
        if len(candidate) <= len(self.shown) or len(candidate) < 2:
            return ""
        self.shown = candidate
        return candidate


class Refiner:
    """在线解码始终在采集消费线程。复核只保留每个来源最新的一份待处理音频。"""

    def __init__(self, model, options, output, status):
        from overlap_separator import OverlapSeparator
        from speaker_tracker import SpeakerTracker

        mode = options["speakers"]
        self.model, self.output, self.status = model, output, status
        self.asr = options.get("asr", "balanced")
        self.variant = options.get("whisper_variant", "small")
        self.trackers = {}
        self.tracker = None if mode == "off" else SpeakerTracker
        self.separator = OverlapSeparator() if mode == "separate" else None
        self.guard = SpeechGuard()
        self.lock = Lock()
        self.active = {}
        self.pending = {}
        self.ending = Event()
        self.closed = Event()
        self.tasks = Queue(maxsize=5)
        self.ready = Event()
        self.model_lock = Lock()
        self.corrector = None
        self.enhance = self.asr != "fast" and model.language == "ja"
        if not self.enhance:
            self.ready.set()
        self.checker = Thread(target=self.check, daemon=True, name="preview-verifier")
        if self.enhance:
            self.checker.start()
        # Whisper 在 CPU 上一次可能需要数十秒。只允许一个语段进入大模型，
        # 其余语段仍由实时引擎按顺序完成，避免字幕和翻译历史越积越晚。
        self.whisper_thread = None
        self.whisper_idle = Event()
        self.whisper_jobs = Queue()
        self.whisper_pending = {}
        if self.asr == "whisper":
            self.whisper_idle.set()
            self.whisper_thread = Thread(target=self.whisper_loop, daemon=True, name="whisper")
            self.whisper_thread.start()
        self.thread = Thread(target=self.run, daemon=True, name="finals")
        self.thread.start()

    def preview(self, key, lane, text, *, neural=False):
        with self.lock:
            if neural and key not in self.active:
                return
            state = self.active.setdefault(key, Agreement())
            clean = self.guard.filter(text, preview=True, speaker=lane)
            if self.enhance:
                clean = state.accept(clean, neural=neural)
            else:
                state.shown = clean
            if clean:
                self.output.submit(key, lane, clean, False)

    def offer(self, key, lane, samples):
        with self.lock:
            self.active.setdefault(key, Agreement())
            self.pending[lane] = (key, samples)

    def check(self):
        try:
            from corrector import Corrector

            self.corrector = Corrector()
        except Exception as exc:
            self.enhance = False
            self.status(f"日语增强不可用（{type(exc).__name__}），继续流式识别。")
        finally:
            self.ready.set()
        while self.enhance and not self.ending.wait(0.012):
            with self.lock:
                if not self.pending:
                    continue
                lane = next(iter(self.pending))
                key, samples = self.pending.pop(lane)
            try:
                with self.model_lock:
                    result = self.corrector(samples)
                self.preview(key, lane, result, neural=True)
            except Exception as exc:
                self.enhance = False
                self.status(f"暂时停用句中复核（{type(exc).__name__}）。")

    def add(self, key, lane, result, audio):
        with self.lock:
            self.pending.pop(lane, None)
            state = self.active.pop(key, None)
        if not audio.size:
            self.output.submit(key, lane, "", True)
            return
        # 极短发言可能在第一次复核前结束。先占据正确的字幕位置。
        if result and not (state and state.shown):
            text = self.guard.filter(result, preview=True, speaker=lane)
            if text:
                self.output.submit(key, lane, text, False)
        try:
            self.tasks.put_nowait((key, lane, result, audio))
        except Full:
            self.status("正在追赶音频，部分句子暂用快速识别。")
            self.finish_line(key, lane, result)

    def decode_track(self, track):
        decoder = Decoder(self.model)
        decoder.feed(track)
        return decoder.read(True)

    def finish_line(self, key, label, value):
        with self.lock:
            if self.closed.is_set():
                return
            self.whisper_pending.pop(key, None)
            self.output.submit(key, label, self.guard.filter(value, speaker=label), True)

    def whisper_loop(self):
        from resources import whisper_folder
        from whisper_asr import WhisperCorrector

        try:
            self.status("正在加载 Whisper " + self.variant + "，可继续看流式预览。")
            whisper = WhisperCorrector(
                whisper_folder(self.variant), self.model.language, self.variant
            )
            self.status("Whisper " + self.variant + " 已就绪，正在听写。")
        except Exception as exc:
            detail = str(exc) if str(exc).startswith("Whisper 文件") else "Whisper 加载失败。"
            self.status(detail + " 已改用内置识别。")
            whisper = None
        # 一个任务对应一段语音，双人分离时包含两个轨道。只有本线程能调用 Whisper。
        while (job := self.whisper_jobs.get()) is not None:
            for key, label, fallback, track in job:
                if self.closed.is_set():
                    return
                value = ""
                if whisper is not None:
                    try:
                        value = whisper(track)
                    except Exception as exc:
                        self.status(f"Whisper 处理失败（{type(exc).__name__}），已改用内置识别。")
                        whisper = None
                self.finish_line(key, label, value or fallback)
            if whisper is not None:
                self.whisper_idle.set()

    def run(self):
        while not self.closed.is_set():
            try:
                key, lane, raw, audio = self.tasks.get(timeout=0.05)
            except Empty:
                if self.ending.is_set():
                    return
                continue
            try:
                tracks = self.separator.separate(audio) if self.separator else [audio]
                results = []
                for track in tracks:
                    value = ""
                    if self.ready.wait(3) and self.corrector:
                        with self.model_lock:
                            value = self.corrector(track)
                        if value and len(tracks) == 1:
                            value = restore_pauses(raw, value)
                    value = value or (raw if len(tracks) == 1 else self.decode_track(track))
                    if value and all(value != candidate for candidate, _ in results):
                        results.append((value, track))
                if not results:
                    results.append((raw, audio))
                review = self.whisper_idle.is_set()
                jobs = []
                for i, (value, track) in enumerate(results):
                    label = lane
                    if self.tracker and value:
                        if lane not in self.trackers:
                            self.trackers[lane] = self.tracker()
                        voice = self.trackers[lane].identify(track)
                        if voice:
                            label += f" · {voice} 号"
                    if len(results) > 1:
                        label += (" · A", " · B")[i]
                    if not review:
                        self.finish_line(key + i, label, value)
                        continue
                    # 校正未返回时也要把句尾和短句及时译完，校正只修改这一条。
                    interim = self.guard.filter(value, preview=True, speaker=label)
                    if interim:
                        self.output.submit(key + i, label, interim, False, complete_source=True)
                    jobs.append((key + i, label, value, track))
                if jobs:
                    self.whisper_idle.clear()
                    with self.lock:
                        for index, label, value, _ in jobs:
                            self.whisper_pending[index] = (label, value)
                    self.whisper_jobs.put(jobs)
            except Exception as exc:
                self.status(f"校正失败（{type(exc).__name__}），保留快速识别。")
                self.finish_line(key, lane, raw)

    def close(self):
        self.ending.set()
        if self.checker.is_alive():
            self.checker.join(2)
        self.thread.join(5)
        if self.whisper_thread:
            self.whisper_jobs.put(None)
            self.whisper_thread.join(45)
        with self.lock:
            if self.thread.is_alive() or self.whisper_pending:
                self.status("部分校正未完成，保留内置识别结果。")
            self.closed.set()
            for key, (label, value) in self.whisper_pending.items():
                self.output.submit(key, label, self.guard.filter(value, speaker=label), True)
            self.whisper_pending.clear()
