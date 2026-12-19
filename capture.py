"""Loss-bounded input for the streaming recognizer. All delivery is serialized."""

from collections import deque
from threading import Event
from time import monotonic

import numpy as np

RATE = 16_000
BLOCK = 512
PERIOD = BLOCK / RATE


class _Input:
    """One independent WASAPI clock, resampler and packetizer per source."""

    def __init__(self, name, device, emit, wake):
        self.name, self.device = name, device
        self.emit, self.wake = emit, wake
        self.rate = round(device["defaultSampleRate"])
        self.channels = int(device["maxInputChannels"])
        if self.channels < 1 or self.rate <= 0:
            raise RuntimeError(f"{name}设备没有可用的输入通道。")
        self.frames = round(self.rate * PERIOD)
        self.recent = deque(maxlen=8)
        self.leftover = np.empty(0, np.float32)
        self.resampler = None
        if self.rate != RATE:
            from soxr import ResampleStream

            # Streaming SoXR preserves fractional phase across 44.1 kHz buffers.
            self.resampler = ResampleStream(self.rate, RATE, 1, dtype="float32", quality="LQ")
        self.last_audio = self.next_silence = None

    def callback(self, data, frames, clock, flags):
        # The native callback must not execute inference, Qt or user callbacks.
        if data:
            self.recent.append(data)
            self.wake.set()
        return None, self._continue

    def open(self, pa, module):
        self._continue = module.paContinue
        self.stream = pa.open(
            format=module.paFloat32,
            channels=self.channels,
            rate=self.rate,
            input=True,
            input_device_index=self.device["index"],
            frames_per_buffer=self.frames,
            stream_callback=self.callback,
        )

    def drain_one(self, now):
        if self.recent:
            raw = self.recent.popleft()
            samples = np.frombuffer(raw, np.float32)
            if self.channels > 1:
                samples = samples.reshape(-1, self.channels).mean(axis=1)
            self.last_audio = now
            self.next_silence = now + 3 * PERIOD
        elif self.next_silence is not None and now >= self.next_silence:
            # WASAPI can stop delivering frames immediately when playback ends.
            # Flush filter delay and feed the VAD a bounded tail of silence.
            if now - self.last_audio > 2:
                self.next_silence = None
                return
            samples = np.zeros(self.frames, np.float32)
            self.next_silence += PERIOD
        else:
            return

        if not np.isfinite(samples).all():
            samples = np.where(np.isfinite(samples), samples, np.float32(0))
        if self.resampler is not None:
            samples = self.resampler.resample_chunk(samples)
        if self.leftover.size:
            samples = np.concatenate((self.leftover, samples))
        while samples.size >= BLOCK:
            self.emit(self.name, np.clip(samples[:BLOCK], -1.0, 1.0))
            samples = samples[BLOCK:]
        self.leftover = samples.copy()


def playback_devices():
    """只列出系统的播放端点，不为用户选择或打开录音设备。"""
    import capture_system_or_process_audio as cspa

    return [
        (d.name, d.device_id)
        for d in cspa.discover(include_inputs=False).output_devices
        if d.device_id
    ]


def _native(source, emit, status, stop):
    """用 WASAPI 端点 ID 打开系统回环，避免依赖 PortAudio 临时数字编号。"""
    from contextlib import ExitStack

    import capture_system_or_process_audio as cspa

    targets = []
    if source.startswith("speaker:"):
        device_id = source.removeprefix("speaker:")
        if not device_id or device_id not in {key for _, key in playback_devices()}:
            raise LookupError("所选播放设备已断开")
        targets.append(("系统", cspa.device(device_id)))
    elif source in ("system", "both"):
        targets.append(("系统", cspa.default_output(default_device_mode="follow")))
    if source in ("mic", "both"):
        targets.append(("麦克风", cspa.microphone(default_device_mode="follow")))
    converter = cspa.OutputConverter(rate=RATE, channels=1, sample_format="f32")
    with ExitStack() as stack:
        # 两路独立捕获，保留各自的时钟和说话人标签。不要在采集层混音。
        streams = [
            (
                label,
                stack.enter_context(
                    cspa.capture(target, output_converter=converter, silence_on_idle=True)
                ),
                bytearray(),
            )
            for label, target in targets
        ]
        status("正在采集" + "和".join(name for name, _, _ in streams) + "音频")
        size = BLOCK * 4
        while not stop.is_set():
            for name, stream, tail in streams:
                if stop.is_set():
                    return
                result = stream.read(frames=BLOCK, timeout_ms=18 if len(streams) > 1 else 55)
                if result.failure is not None or result.reason in (
                    cspa.PartialReason.FAILURE,
                    cspa.PartialReason.EOF,
                    cspa.PartialReason.CANCELLED,
                ):
                    raise OSError(f"{name}音频连接已中断")
                if result.reason == cspa.PartialReason.BOUNDARY:
                    tail.clear()
                # WASAPI 每次交付的采样数可变，先凑够 Silero 所需的 512 个点。
                for block in result.blocks:
                    tail.extend(block.to_bytes())
                while len(tail) >= size:
                    samples = np.frombuffer(tail[:size], dtype=np.float32)
                    del tail[:size]
                    if not np.isfinite(samples).all():
                        np.nan_to_num(samples, copy=False)
                    emit(name, np.clip(samples, -1.0, 1.0))


def run(source, emit, status, stop):
    """标签页完全独立。采集失败时只尝试同种来源，不会偷偷改用麦克风。"""
    if stop.is_set():
        return
    if source == "tab":
        from browser_audio import run_tab

        return run_tab(emit, status, stop)
    pinned = source.startswith("speaker:")
    if not pinned and source not in ("system", "mic", "both"):
        raise ValueError(f"未知音频源 {source!r}")
    try:
        return _native(source, emit, status, stop)
    except Exception as exc:
        if stop.is_set():
            return
        if pinned:
            raise RuntimeError(
                "无法打开指定的播放设备。请在「声音来源」重新选耳机或扬声器，或选「系统声音」。"
            ) from exc
        status("音频设备连接失败，正在重新查找 Windows 默认设备…")
    if stop.wait(0.12):
        return
    try:
        return _portaudio(source, emit, status, stop)
    except (OSError, LookupError, ValueError, RuntimeError) as exc:
        if source == "mic":
            message = "无法打开麦克风。请检查 Windows 的默认输入设备和麦克风权限。"
        elif source == "both":
            message = "无法同时打开系统和麦克风。请分别测试两项，并检查默认输入、输出和麦克风权限。"
        else:
            message = "无法打开系统声音。请在「声音来源」里点选正在播放的耳机或扬声器，网页直播也可选「浏览器标签页」。"
        raise RuntimeError(message) from exc


def _portaudio(source, emit, status, stop):
    """原生后端不可用时，重新枚举兼容后端的默认设备。"""
    import pyaudiowpatch as audio

    wake = Event()
    with audio.PyAudio() as pa:
        inputs = []
        for kind, name in (("system", "系统"), ("mic", "麦克风")):
            if source not in (kind, "both"):
                continue
            if stop.is_set():
                return
            try:
                device = (
                    pa.get_default_wasapi_loopback()
                    if kind == "system"
                    else pa.get_default_wasapi_device(d_in=True)
                )
                if bool(device["isLoopbackDevice"]) != (kind == "system"):
                    raise ValueError("默认音频设备类型不匹配")
                lane = _Input(name, device, emit, wake)
                lane.open(pa, audio)
            except (OSError, LookupError, ValueError) as exc:
                raise RuntimeError(
                    f"无法打开{name}音频，请检查 Windows 默认设备和权限后重试。{exc}"
                ) from exc
            inputs.append(lane)
        status("正在采集" + "和".join(lane.name for lane in inputs) + "音频")
        check_at = monotonic() + 1
        while not stop.is_set():
            if not any(s.recent for s in inputs):
                wake.wait(PERIOD)
                wake.clear()
            now = monotonic()
            for lane in inputs:
                if stop.is_set():
                    return
                if now >= check_at and not lane.stream.is_active():
                    raise RuntimeError(f"{lane.name}设备已断开，请确认默认设备并重新开始。")
                lane.drain_one(now)
            if now >= check_at:
                check_at = now + 1
