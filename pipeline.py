"""Live sessions. Capture, online decoding, correction and translation never wait on the UI."""

import itertools
from dataclasses import dataclass
from queue import Empty, Full, Queue
from threading import Condition, Event, Thread
from time import monotonic

from recognition import Decoder, Lane, Model, Voice, vad_model
from refinement import Refiner
from speech_guard import SpeechGuard
from translate import Api, Context, Local


def background(fn, name):
    t = Thread(target=fn, name=name, daemon=True)
    t.start()
    return t


@dataclass
class Line:
    speaker: str
    source: str = ""
    translated: str = ""
    requested: float = 0.0
    final: bool = False


class Subtitles:
    """One replaceable pending translation per line. Final updates have priority."""

    def __init__(self, options, emit, status, factory=None):
        self.emit, self.status = emit, status
        self.context = Context()
        self.lines = {}
        self.pending = {}
        self.active = {}
        self.cv = Condition()
        self.closed = False
        self.enabled = options["translate"]
        self.online = options["engine"] == "api"
        # 两次预览之间至少相隔的秒数。降低它可以早看到修订，也会增加在线请求与费用。
        self.interval = 0.70 if self.online else 0.24
        self.stable_japanese = options.get("language") == "ja" and options.get("asr") in (
            "balanced",
            "whisper",
        )
        self.backoff = 0.0
        self.filter = SpeechGuard()
        self.workers = []
        if self.enabled:

            def start():
                try:
                    backend = (factory or (Api if self.online else Local))(options)
                except Exception as exc:
                    with self.cv:
                        self.enabled = False
                        self.status(f"翻译初始化失败，请检查模型文件。{type(exc).__name__}")
                        for key in list(self.pending):
                            if self.lines[key].final:
                                self.finish(key)
                        self.pending.clear()
                    return
                if self.online:
                    self.workers.append(background(lambda: self.worker(backend), "translation-2"))
                self.worker(backend)

            self.workers.append(background(start, "translation"))

    def display(self, key, done=False):
        row = self.lines[key]
        self.emit(key, row.speaker, row.source, row.translated, done)

    def finish(self, key):
        self.display(key, True)
        self.lines.pop(key, None)
        self.pending.pop(key, None)
        self.cv.notify_all()

    def submit(self, key, speaker, text, final, *, complete_source=False):
        with self.cv:
            if self.closed:
                return
            if not text:
                self.lines.pop(key, None)
                self.pending.pop(key, None)
                self.active.pop(key, None)
                self.emit(key, speaker, "", "", True)
                self.cv.notify_all()
                return
            row = self.lines.setdefault(key, Line(speaker))
            if row.final:
                return
            if final or not text.startswith(row.source):
                # Invalidate in-flight preview tokens, even for the same text.
                self.active.pop(key, None)
                # 只有真正改变含义的修订才清旧译文。相同句子的流式补全不回闪。
                if text != row.source and not text.startswith(row.source):
                    row.translated = ""
            row.speaker, row.source, row.final = speaker, text, final
            if not self.enabled or monotonic() < self.backoff:
                if final:
                    row.translated = ""
                    self.finish(key)
                else:
                    self.display(key)
                return
            self.display(key)
            # 过短的日语词头和未听全的金额常被整句重译。原文照常显示，
            # 只延后这一小段的翻译请求，定稿和其他语言不受此规则限制。
            incomplete = self.stable_japanese and (
                len(text) < 5 or text[-1] in "一二三四五六七八九十百千万億0123456789"
            )
            if not final and not complete_source and (len(text) < 2 or incomplete):
                self.pending.pop(key, None)
                return
            if final or complete_source or len(text) >= 2:
                self.pending[key] = 0 if final else row.requested + self.interval
                if len(self.pending) > 12:
                    oldest = next((k for k in self.pending if self.lines[k].final), None)
                    if oldest is not None:
                        self.lines[oldest].translated = ""
                        self.finish(oldest)
                        self.status("翻译服务响应过慢，已保留部分原文并追赶直播。")
                self.cv.notify_all()

    def take(self):
        with self.cv:
            while not self.closed:
                ready = [(due, key) for key, due in self.pending.items() if key not in self.active]
                if not ready:
                    self.cv.wait()
                    continue
                due, key = min(ready)
                delay = due - monotonic()
                if delay > 0:
                    self.cv.wait(delay)
                    continue
                del self.pending[key]
                row = self.lines[key]
                token = self.active[key] = object()
                row.requested = monotonic()
                return key, token, row.speaker, row.source, row.final

    def worker(self, backend):
        while job := self.take():
            key, token, speaker, text, final = job

            def update(content, key=key, token=token):
                with self.cv:
                    if self.closed or self.active.get(key) is not token:
                        return False
                    cleaned = self.filter.filter(content, preview=True)
                    row = self.lines[key]
                    # A revised prefix should not blink back to its first token.
                    if (
                        cleaned
                        and not row.translated.startswith(cleaned)
                        and len(cleaned) >= len(row.translated)
                    ):
                        row.translated = cleaned
                        self.display(key)
                    return True

            error = None
            try:
                value = backend(speaker, text, self.context.before(key), final, update)
                value = self.filter.filter(value, preview=True)
            except Exception as exc:
                code = getattr(getattr(exc, "response", None), "status_code", None)
                error = str(code or type(exc).__name__)
                value = ""
            with self.cv:
                if self.closed or self.active.get(key) is not token:
                    continue
                self.active.pop(key)
                if error:
                    self.status(f"翻译失败（{error}），请检查接口或模型。仍会显示原文。")
                    self.backoff = monotonic() + (10 if error in ("401", "403", "429") else 2)
                if final:
                    self.lines[key].translated = value
                    self.context.add(key, speaker, text, value)
                    self.finish(key)
                elif value and self.lines[key].translated != value:
                    self.lines[key].translated = value
                    self.display(key)
                self.cv.notify_all()

    def close(self, grace=1.5):
        with self.cv:
            self.cv.wait_for(lambda: not self.lines, grace)
            self.closed = True
            for key in list(self.lines):
                row = self.lines[key]
                # Never export an interrupted draft as a completed translation.
                if row.final:
                    row.translated = ""
                else:
                    row.source = row.translated = ""
                self.finish(key)
            self.cv.notify_all()
        for thread in self.workers:
            thread.join(0.08)


class Session:
    def __init__(self, settings, emit, status, capture_fn=None):
        self.settings, self.emit, self.status = settings, emit, status
        self.stop = Event()
        self.audio = Queue(maxsize=128)
        self.capture_fn = capture_fn
        self.error = ""
        self.dropped = False

    def capture(self):
        import capture

        def send(lane, samples):
            try:
                self.audio.put_nowait((lane, samples))
            except Full:
                self.dropped = True

        try:
            (self.capture_fn or capture.run)(self.settings["source"], send, self.status, self.stop)
        except Exception as exc:
            self.error = str(exc)
        finally:
            self.stop.set()

    def run(self):
        options = self.settings
        self.status("正在载入流式模型…")
        model = Model(options["language"])
        vad = vad_model()
        if self.stop.is_set():
            return
        output = Subtitles(options, self.emit, self.status)
        finals = Refiner(model, options, output, self.status)
        numbers = itertools.count(0, 2)
        lanes, ids = {}, {}

        def number(lane):
            # 两个编号给一段混音保留 A、B 两个位置，永不复用上一句的键。
            if lane not in ids:
                ids[lane] = next(numbers)
            return ids[lane]

        def received(lane, result, audio):
            key = number(lane)
            if audio is None:
                finals.preview(key, lane, result)
            else:
                del ids[lane]
                finals.add(key, lane, result, audio)

        capture_thread = background(self.capture, "audio-input")
        try:
            while not self.stop.is_set() or not self.audio.empty():
                if self.dropped:
                    self.dropped = False
                    while self.audio.qsize() > 8:
                        self.audio.get_nowait()
                    for lane in lanes.values():
                        lane.flush()
                    self.status("设备负载偏高，已跳过积压音频。")
                try:
                    name, samples = self.audio.get(timeout=0.06)
                except Empty:
                    continue
                if name not in lanes:

                    def check(audio, lane=name):
                        if finals.enhance:
                            finals.offer(number(lane), lane, audio)

                    lanes[name] = Lane(
                        Decoder(model),
                        Voice(vad),
                        lambda text, wav, lane=name: received(lane, text, wav),
                        split=options["speakers"] == "separate",
                        on_check=check if finals.enhance else None,
                    )
                lanes[name].push(samples)
            for lane in lanes.values():
                lane.flush()
        finally:
            self.stop.set()
            capture_thread.join(1.0)
            finals.close()
            output.close(grace=5 if output.online else 2)
        if self.error:
            raise RuntimeError(self.error)
