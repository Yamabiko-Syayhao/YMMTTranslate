"""Exercise Api and Subtitles together over real loopback HTTP, without credentials."""

import json
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Condition, Event, Thread

from pipeline import Subtitles
from translate import Api


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        case = self.server.case
        case.requests.append((self.path, self.headers.get("Authorization"), request))
        try:
            case.respond(self, request)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # A superseded preview is allowed to stop reading mid-response.
            pass
        except Exception as exc:
            case.server_errors.append(exc)

    def json(self, content, status=200):
        data = (
            {"choices": [{"message": {"content": content}}]}
            if status == 200
            else {"error": {"message": content}}
        )
        encoded = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=UTF-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def begin(self):
        # HTTP/1.0 with a close-delimited response makes a premature EOF
        # distinguishable from a terminal SSE event even for status 200.
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.end_headers()
        self.wfile.write(b": keepalive\r\n\r\n")
        self.event({"choices": [{"delta": {"role": "assistant"}}]})

    def event(self, frame):
        data = json.dumps(frame, ensure_ascii=False) if isinstance(frame, dict) else frame
        self.wfile.write(("data: " + data + "\r\n\r\n").encode())
        self.wfile.flush()

    def token(self, value):
        self.event({"choices": [{"delta": {"content": value}}]})


class ApiIntegration(unittest.TestCase):
    def setUp(self):
        self.requests, self.events, self.status, self.server_errors = [], [], [], []
        self.changed = Condition()
        self.release = Event()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.server.case = self
        self.thread = Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)

    def stop(self):
        self.release.set()
        if hasattr(self, "output"):
            self.output.close(grace=0)
            for worker in self.output.workers:
                worker.join(3)
        if hasattr(self, "api"):
            self.api.client.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)
        self.assertFalse(self.server_errors, self.server_errors)

    def start(self, respond, **options):
        self.respond = respond
        settings = dict(
            engine="api",
            translate=True,
            target="简体中文",
            model="test",
            api_base=f"http://127.0.0.1:{self.server.server_port}/v1/",
            api_key="loopback-test-only",
            language="ja",
        )
        settings.update(options)
        self.api = Api(settings)
        self.output = Subtitles(settings, self.emit, self.status.append, factory=lambda _: self.api)

    def emit(self, *row):
        with self.changed:
            self.events.append(row)
            self.changed.notify_all()

    def wait_for(self, match):
        with self.changed:
            ok = self.changed.wait_for(lambda: any(match(*e) for e in self.events), timeout=5)
            self.assertTrue(ok, (self.events, self.status, self.server_errors))

    def final(self, key):
        self.wait_for(lambda i, who, src, dst, done: i == key and done)
        return next(row for row in self.events if row[0] == key and row[-1])

    def test_first_token_is_visible_before_the_server_sends_the_second(self):
        def respond(h, request):
            h.begin()
            h.token("晚")
            self.release.wait(8)
            h.token("上")
            h.token("好。")
            h.event({"choices": [{"delta": {}, "finish_reason": "stop"}]})
            h.event({"choices": [], "usage": {"completion_tokens": 3}})
            h.event("[DONE]")

        self.start(respond)
        self.output.submit(0, "A", "こんばんは。", True)
        self.wait_for(lambda i, who, src, dst, done: dst == "晚" and not done)
        self.assertFalse(any(row[-1] for row in self.events))
        self.assertEqual(self.output.context.before(1), [])
        self.release.set()
        self.assertEqual(self.final(0), (0, "A", "こんばんは。", "晚上好。", True))
        self.assertEqual(
            [e[3] for e in self.events if e[3] and not e[4]], ["晚", "晚上", "晚上好。"]
        )
        path, auth, request = self.requests[0]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(auth, "Bearer loopback-test-only")
        self.assertTrue(request["stream"])
        self.assertEqual(self.output.context.before(1), [("A", "こんばんは。", "晚上好。")])

    def test_context_excludes_later_or_tentative_turns_and_only_matching_terms_are_sent(self):
        self.start(
            lambda h, req: h.json("星野到了。"),
            api_key="",
            glossary="星=星\n星野=星野同学\n田中=田中老师\n没有等号",
        )
        for i in (1, 2, 3, 4, 12):
            self.output.context.add(i, "A", f"src{i}", f"dst{i}")
        self.output.submit(8, "B", "星野が来た。", True)
        self.assertEqual(self.final(8)[3], "星野到了。")
        _, auth, body = self.requests[0]
        self.assertIsNone(auth)
        self.assertEqual([m["role"] for m in body["messages"]], ["system", "user"])
        self.assertIn("只输出这一句译文", body["messages"][0]["content"])
        data = json.loads(body["messages"][1]["content"])
        self.assertEqual(data["发言"], "B")
        self.assertEqual(data["当前字幕"], "星野が来た。")
        self.assertEqual(data["术语"], {"星野": "星野同学", "星": "星"})
        self.assertEqual(
            data["历史对话"],
            [{"发言": "A", "原文": f"src{i}", "译文": f"dst{i}"} for i in (2, 3, 4)],
        )

    def test_late_preview_cannot_overwrite_final_even_for_unchanged_source(self):
        def respond(h, request):
            if len(self.requests) == 1:
                h.begin()
                h.token("草稿")
                self.release.wait(8)
                h.token("迟到")
                h.event("[DONE]")
            else:
                h.json("明天见。")

        self.start(respond)
        self.output.submit(2, "B", "また明日", False)
        self.wait_for(lambda i, who, src, dst, done: dst == "草稿")
        self.assertEqual(self.output.context.before(3), [])
        self.output.submit(2, "B", "また明日", True)
        self.assertEqual(self.final(2), (2, "B", "また明日", "明天见。", True))
        self.release.set()
        # Join the old HTTP call before checking for late UI writes.
        self.output.close(grace=0)
        for worker in self.output.workers:
            worker.join(3)
            self.assertFalse(worker.is_alive())
        self.assertEqual(len(self.requests), 2)
        self.assertNotEqual(self.requests[0][2]["messages"][0], self.requests[1][2]["messages"][0])
        self.assertFalse(any("迟到" in e[3] for e in self.events))
        self.assertEqual(
            [e for e in self.events if e[-1]], [(2, "B", "また明日", "明天见。", True)]
        )
        self.assertEqual(self.output.context.before(3), [("B", "また明日", "明天见。")])

    def test_older_preview_tokens_never_attach_to_new_source(self):
        entered = Event()

        def respond(h, request):
            if len(self.requests) == 1:
                h.begin()
                entered.set()
                self.release.wait(8)
                h.token("旧译文")
                h.event("[DONE]")
            else:
                h.json("新译文")

        self.start(respond)
        self.output.submit(3, "A", "雨です", False)
        self.assertTrue(entered.wait(5))
        self.output.submit(3, "A", "晴れです", False)
        self.release.set()
        self.wait_for(lambda i, who, src, dst, done: dst == "新译文")
        self.assertFalse(any(e[2:4] == ("晴れです", "旧译文") for e in self.events))
        self.assertEqual(self.output.context.before(4), [])

    def test_unsupported_thinking_and_stream_flags_fall_back_to_json(self):
        def respond(h, request):
            if "thinking" in request:
                h.json("unsupported parameter", 400)
            elif request["stream"]:
                h.json("no streams here", 422)
            else:
                h.json("欢迎回来。")

        self.start(respond, model="deepseek-chat")
        self.output.submit(0, "A", "おかえり", True)
        self.assertEqual(self.final(0)[3], "欢迎回来。")
        self.assertEqual(
            [("thinking" in r, r["stream"]) for _, _, r in self.requests],
            [(True, True), (False, True), (False, False)],
        )
        self.assertFalse(self.status)

    def assert_source_only_after_interruption(self, respond):
        self.start(respond)
        self.output.submit(0, "A", "本日のニュース", True)
        self.assertEqual(self.final(0), (0, "A", "本日のニュース", "", True))
        self.assertTrue(self.status)
        self.assertEqual(self.output.context.before(1), [])
        self.output.submit(1, "B", "こんばんは", True)
        self.assertEqual(self.final(1)[3], "")
        self.assertEqual(len(self.requests), 1, "Backoff must prevent a second request")
        self.assertNotIn("loopback-test-only", str(self.status))

    def test_error_frame_clears_partial_token_and_enters_backoff(self):
        def respond(h, request):
            h.begin()
            h.token("半句")
            h.event({"error": {"message": "upstream interrupted"}})

        self.assert_source_only_after_interruption(respond)

    def test_unterminated_sse_does_not_commit_a_fragment(self):
        def respond(h, request):
            h.begin()
            h.token("半句")
            # Clean transport EOF without finish_reason or [DONE].

        self.assert_source_only_after_interruption(respond)

    def test_http_429_keeps_original_without_logging_server_body(self):
        self.assert_source_only_after_interruption(
            lambda h, req: h.json("private server body", 429)
        )
        self.assertIn("429", str(self.status))
        self.assertNotIn("private server body", str(self.status))


if __name__ == "__main__":
    unittest.main()
