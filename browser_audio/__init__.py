"""Local, single-tab audio relay. No Qt object here belongs to the UI thread."""

import json
import re
import secrets
import webbrowser
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from time import monotonic

import numpy as np
from PyQt6.QtCore import QCoreApplication, QEventLoop, QLocale, QObject, QTimer
from PyQt6.QtNetwork import QHostAddress
from PyQt6.QtWebSockets import QWebSocketServer

from capture import BLOCK, PERIOD, RATE

ROOT = Path(__file__).resolve().parent


def _assets(websocket_url, page):
    language = QLocale.system().name().split("_")[0]
    catalog = json.loads((ROOT / "capture_strings.json").read_text("utf-8"))
    messages = {k: v[language] for k, v in catalog.items() if language in v}
    html = (ROOT / "index.html").read_text("utf-8")
    if messages:
        pattern = "|".join(re.escape(key) for key in sorted(messages, key=len, reverse=True))
        html = re.sub(pattern, lambda m: escape(messages[m.group()]), html)
        html = html.replace('lang="zh-CN"', f'lang="{language}"', 1)
    config = json.dumps(
        dict(websocketUrl=websocket_url, sampleRate=RATE, chunkSize=BLOCK, messages=messages),
        ensure_ascii=True,
    ).replace("<", "\\u003c")
    html = html.replace("</head>", f"<script>window.YUMEMITA_AUDIO={config};</script></head>")
    return {
        page: ("text/html", html.encode("utf-8")),
        "/capture.js": ("text/javascript", (ROOT / "capture.js").read_bytes()),
        "/capture-worklet.js": ("text/javascript", (ROOT / "capture-worklet.js").read_bytes()),
    }


class _Page(BaseHTTPRequestHandler):
    timeout = 3

    def do_GET(self):
        if self.headers.get("Host") != self.server.host:
            return self.send_error(403)
        item = self.server.assets.get(self.path)
        if item is None:
            return self.send_error(404)
        mime, body = item
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.end_headers()
        try:
            self.wfile.write(body)
        except ConnectionError:
            pass

    def log_message(self, *args):
        pass


class _Relay(QObject):
    """All socket callbacks run on capture.run's worker event loop."""

    def __init__(self, origin, emit, status, stop):
        super().__init__()
        self.origin, self.emit, self.status, self.stop = origin, emit, status, stop
        self.path = "/" + secrets.token_urlsafe(24)
        self.socket = self.error = self.last_frame = None
        self.started = False
        self.loop = QEventLoop(self)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.server = QWebSocketServer("YumeMita", QWebSocketServer.SslMode.NonSecureMode, self)
        self.server.originAuthenticationRequired.connect(self._authenticate)
        self.server.newConnection.connect(self._accept)
        if not self.server.listen(QHostAddress("127.0.0.1"), 0):
            raise OSError(self.server.errorString())
        self.address = f"ws://127.0.0.1:{self.server.serverPort()}{self.path}"

    def _authenticate(self, auth):
        auth.setAllowed(auth.origin() == self.origin)

    def _accept(self):
        while self.server.hasPendingConnections():
            peer = self.server.nextPendingConnection()
            peer.setParent(self)
            peer.disconnected.connect(peer.deleteLater)
            if (
                self.socket is not None
                or self.stop.is_set()
                or peer.origin() != self.origin
                or peer.requestUrl().path() != self.path
            ):
                peer.close()
                continue
            self.socket = peer
            peer.setMaxAllowedIncomingFrameSize(BLOCK * 4)
            peer.setMaxAllowedIncomingMessageSize(BLOCK * 4)
            peer.textMessageReceived.connect(self._control)
            peer.binaryMessageReceived.connect(self._audio)
            peer.disconnected.connect(self._disconnected)

    def _call(self, callback, *args):
        # Exceptions must propagate to run(), never escape a PyQt slot.
        if self.error is not None or self.stop.is_set():
            return
        try:
            callback(*args)
        except Exception as exc:
            self.error = exc
            self.loop.quit()

    def _control(self, message):
        if self.sender() is not self.socket:
            return
        if not self.started and message == "start":
            self.started = True
            self._call(self.status, "正在接收标签页音频")
        else:
            self.socket.close()

    def _audio(self, data):
        if self.sender() is not self.socket:
            return
        if not self.started or len(data) != BLOCK * 4:
            self.socket.close()
            return
        samples = np.frombuffer(bytes(data), dtype="<f4")
        if not np.isfinite(samples).all() or np.abs(samples).max() > 1:
            self.socket.close()
            return
        self.last_frame = monotonic()
        self._call(self.emit, "标签页", samples.copy())

    def _disconnected(self):
        if self.sender() is self.socket:
            self.socket = None
            self.started = False
            self._call(self.status, "共享已停止，可在浏览器中重新选择标签页")

    def _tick(self):
        if self.stop.is_set():
            self.loop.quit()
        elif self.last_frame is not None and 3 * PERIOD < monotonic() - self.last_frame < 2:
            self._call(self.emit, "标签页", np.zeros(BLOCK, np.float32))

    def close(self):
        self.timer.stop()
        self.server.close()
        if self.socket is not None:
            peer, self.socket = self.socket, None
            peer.abort()


def run_tab(emit, status, stop):
    """Open a temporary control page. Only a user-selected browser tab may send PCM."""
    if QCoreApplication.instance() is None:
        raise RuntimeError("请在桌面应用中启动标签页音频。")
    with ThreadingHTTPServer(("127.0.0.1", 0), _Page) as http:
        http.host = f"127.0.0.1:{http.server_port}"
        origin = "http://" + http.host
        page = "/" + secrets.token_urlsafe(16)
        relay = _Relay(origin, emit, status, stop)
        server = Thread(target=http.serve_forever, args=(0.05,), daemon=True)
        try:
            http.assets = _assets(relay.address, page)
            server.start()
            if stop.is_set():
                return
            if not webbrowser.open(origin + page, new=2):
                raise RuntimeError("请用 Chrome 或 Edge 打开本机共享页面。无法启动默认浏览器。")
            status("请在浏览器中选择标签页并勾选分享音频")
            relay.timer.start(round(PERIOD * 1000))
            relay.loop.exec()
            if relay.error is not None:
                raise relay.error
        finally:
            relay.close()
            if server.is_alive():
                http.shutdown()
                server.join()
