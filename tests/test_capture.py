"""Capture tests use in-memory PCM, a mock PortAudio driver and localhost only."""

import json
import os
import queue
import re
import threading
import time
import unittest
from http.client import HTTPConnection
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PyQt6.QtCore import QUrl
from PyQt6.QtNetwork import QAbstractSocket
from PyQt6.QtTest import QTest
from PyQt6.QtWebSockets import QWebSocket
from PyQt6.QtWidgets import QApplication

import capture


def device(index, rate=16000, channels=1):
    return dict(
        index=index, defaultSampleRate=rate, maxInputChannels=channels, isLoopbackDevice=index == 1
    )


class CaptureTests(unittest.TestCase):
    def test_both_independent_and_stop(self):
        stop = threading.Event()
        self.addCleanup(stop.set)
        timeout = threading.Timer(2, stop.set)
        timeout.start()
        self.addCleanup(timeout.cancel)
        output = {}

        def emit(lane, samples):
            output[lane] = samples
            if len(output) == 2:
                stop.set()

        def fake_stream(input_device_index, stream_callback, **kwargs):
            raw = np.full(512, input_device_index / 4, np.float32).tobytes()
            stream_callback(raw, 512, {}, 0)
            return Mock()

        with patch("pyaudiowpatch.PyAudio") as driver:
            pa = driver.return_value.__enter__.return_value
            pa.get_default_wasapi_loopback.return_value = device(1)
            pa.get_default_wasapi_device.return_value = device(2)
            pa.open.side_effect = fake_stream
            capture._portaudio("both", emit, Mock(), stop)
            driver.return_value.__exit__.assert_called_once()
            pa.get_default_wasapi_device.assert_called_once_with(d_in=True)
        for lane, expected in (("系统", 0.25), ("麦克风", 0.5)):
            self.assertEqual(output[lane].shape, (512,))
            self.assertEqual(output[lane].dtype, np.float32)
            self.assertTrue(np.allclose(output[lane], expected))

    def test_no_microphone_fallback_when_speakers_unavailable(self):
        with patch("pyaudiowpatch.PyAudio") as driver:
            pa = driver.return_value.__enter__.return_value
            pa.get_default_wasapi_loopback.side_effect = LookupError("unavailable")
            with self.assertRaisesRegex(RuntimeError, "系统"):
                capture._portaudio("system", Mock(), Mock(), threading.Event())
            pa.get_default_wasapi_device.assert_not_called()
            pa.open.assert_not_called()

    def test_native_system_capture_does_not_open_a_mic_and_combines_partial_blocks(self):
        import capture_system_or_process_audio as audio

        stop = threading.Event()
        sink = []
        with patch.object(audio, "capture") as factory, patch.object(audio, "microphone") as mic:
            stream = factory.return_value.__enter__.return_value

            def packet(length):
                block = Mock()
                block.to_bytes.return_value = np.full(length, 0.3, np.float32).tobytes()
                return Mock(failure=None, reason=audio.PartialReason.COMPLETE, blocks=[block])

            stream.read.side_effect = [packet(159), packet(160), packet(193)]

            def take(name, pcm):
                sink.append((name, pcm))
                stop.set()

            capture.run("system", take, Mock(), stop)
            mic.assert_not_called()
            self.assertEqual(sink[0][0], "系统")
            self.assertEqual(sink[0][1].shape, (512,))
            self.assertTrue(np.allclose(sink[0][1], 0.3))
            factory.return_value.__exit__.assert_called_once()

    def test_invalid_device_reopens_same_source_only(self):
        stop = threading.Event()
        status = Mock()
        with (
            patch("capture._native", side_effect=OSError(-9996, "Invalid device")),
            patch("capture._portaudio") as pa,
        ):
            capture.run("system", Mock(), status, stop)
            self.assertEqual(pa.call_args.args[0], "system")
            pa.side_effect = OSError(-9996, "Invalid device")
            with self.assertRaisesRegex(RuntimeError, "声音来源"):
                capture.run("system", Mock(), status, stop)
            self.assertEqual(pa.call_count, 2)

    def test_disconnected_pinned_device_does_not_listen_to_another_device(self):
        with (
            patch("capture.playback_devices", return_value=[("另一台", "new")]),
            patch("capture._portaudio") as pa,
        ):
            with self.assertRaisesRegex(RuntimeError, "重新选"):
                capture.run("speaker:missing", Mock(), Mock(), threading.Event())
            pa.assert_not_called()

    def test_stream_resampling_preserves_phase_and_finite_mono(self):
        for rate in (44100, 48000):
            result = []
            lane = capture._Input(
                "系统",
                device(1, rate, 2),
                lambda _, x, result=result: result.append(x),
                threading.Event(),
            )
            x = np.arange(rate * 2) / rate
            tone = np.sin(2 * np.pi * x * 1000)
            stereo = np.stack([tone, np.zeros_like(tone)], axis=1).astype(np.float32)
            for i in range(0, len(stereo), lane.frames):
                lane.recent.append(stereo[i : i + lane.frames].tobytes())
                lane.drain_one(i / rate)
            # Flush the end after the WASAPI clock goes idle.
            for i in range(10):
                lane.drain_one(2.12 + i * capture.PERIOD)
            self.assertTrue(all(p.shape == (512,) and p.dtype == np.float32 for p in result))
            data = np.concatenate(result)
            self.assertGreater(len(data), 32000)
            expected = 0.5 * np.sin(2 * np.pi * np.arange(200, 31800) / 16)
            self.assertTrue(np.allclose(data[200:31800], expected, atol=0.005))
            self.assertLess(float(np.abs(data[-512:]).max()), 1e-4)

    def test_idle_padding_is_bounded_and_retains_last_frames(self):
        result = []
        lane = capture._Input("系统", device(1), lambda _, x: result.append(x), threading.Event())
        lane.drain_one(0)
        self.assertFalse(result)
        lane.recent.append(np.full(300, 0.1, np.float32).tobytes())
        lane.drain_one(1)
        lane.drain_one(1.12)
        lane.drain_one(4)
        self.assertEqual(len(result), 1)
        self.assertTrue(np.allclose(result[0][:300], 0.1))
        self.assertFalse(result[0][300:].any())


class TabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.stop = threading.Event()
        self.frames, self.errors, self.status = [], [], []
        browser = queue.Queue()
        self.clients = []

        def worker():
            try:
                with patch(
                    "webbrowser.open", side_effect=lambda url, **kw: browser.put(url) or True
                ):
                    capture.run("tab", self.receive, self.status.append, self.stop)
            except Exception as exc:
                self.errors.append(exc)
                browser.put(None)

        self.worker = threading.Thread(target=worker, daemon=True)
        self.worker.start()
        self.addCleanup(self.cleanup)
        url = browser.get(timeout=5)
        self.assertTrue(url, self.errors)
        self.page = urlsplit(url)
        self.origin = f"http://{self.page.netloc}"
        code, html = self.fetch(self.page.path)
        self.assertEqual(code, 200)
        config = json.loads(re.search(r"window.YUMEMITA_AUDIO=(.*?);</script>", html).group(1))
        self.assertEqual((config["sampleRate"], config["chunkSize"]), (16000, 512))
        self.url = config["websocketUrl"]

    def receive(self, lane, samples):
        self.frames.append((lane, samples, threading.current_thread()))

    def fetch(self, path, **headers):
        client = HTTPConnection(self.page.hostname, self.page.port, timeout=2)
        try:
            client.request("GET", path, headers=headers)
            response = client.getresponse()
            return response.status, response.read().decode("utf-8")
        finally:
            client.close()

    def cleanup(self):
        self.stop.set()
        self.worker.join(2)
        for client in self.clients:
            client.abort()
        self.assertFalse(self.worker.is_alive())
        self.assertFalse(self.errors)

    def wait_for(self, condition):
        end = time.monotonic() + 3
        while not condition() and not self.errors and time.monotonic() < end:
            QTest.qWait(10)
        self.assertTrue(condition(), (self.status, self.errors))

    def connect(self, url=None, origin=None, rejected=False):
        client = QWebSocket(origin=origin or self.origin)
        self.clients.append(client)
        closed = []
        client.disconnected.connect(lambda: closed.append(True))
        client.errorOccurred.connect(lambda err: closed.append(True))
        client.open(QUrl(url or self.url))
        if rejected:
            self.wait_for(lambda: bool(closed))
        else:
            self.wait_for(lambda: client.state() == QAbstractSocket.SocketState.ConnectedState)
        return client

    def test_page_and_socket_are_session_local(self):
        self.assertEqual(self.page.hostname, "127.0.0.1")
        self.assertEqual(self.fetch("/capture-worklet.js")[0], 200)
        self.assertEqual(self.fetch("/../capture.py")[0], 404)
        self.assertEqual(self.fetch(self.page.path, Host="other.invalid")[0], 403)
        self.connect(origin="https://invalid.example", rejected=True)
        self.connect(url=self.url + "invalid", rejected=True)
        self.assertFalse(self.frames)

    def test_accept_only_active_client_and_reject_invalid_pcm(self):
        client = self.connect()
        client.sendTextMessage("start")
        self.wait_for(lambda: "正在接收标签页音频" in self.status)
        self.connect(rejected=True)
        client.sendBinaryMessage(np.full(512, 0.25, "<f4").tobytes())
        self.wait_for(lambda: bool(self.frames))
        lane, samples, sender = self.frames[0]
        self.assertEqual(lane, "标签页")
        self.assertIs(sender, self.worker)
        self.assertTrue(np.allclose(samples, np.full(512, 0.25, np.float32)))
        client.sendBinaryMessage(np.full(512, np.nan, "<f4").tobytes())
        self.wait_for(lambda: client.state() == QAbstractSocket.SocketState.UnconnectedState)
        self.assertTrue(all(np.isfinite(data).all() for _, data, _ in self.frames))
        self.connect().sendTextMessage("start")
        self.wait_for(lambda: self.status.count("正在接收标签页音频") == 2)
