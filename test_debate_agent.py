import json
import os
import random
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import unittest
from unittest import mock

from debate_eval import SAMPLE_CASES, hard_issues, quality_issues
from debate_agent import enforce_char_limit, generate_debate_reply, openai_chat_completion_response
from server import DebateAgentHandler


class TestDebateAgent(unittest.TestCase):
    def test_enforce_char_limit_caps_length(self) -> None:
        self.assertEqual(len(enforce_char_limit("a" * 300, limit=220)), 220)

    def test_generate_debate_reply_always_nonempty_and_capped(self) -> None:
        with mock.patch.dict(os.environ, {"DEBATE_AGENT_BACKEND": "template"}, clear=False):
            reply = generate_debate_reply({"topic": "AI是否应监管", "stance": "反方", "opponent": "监管会扼杀创新" * 50})
        self.assertTrue(reply)
        self.assertLessEqual(len(reply), 220)
        self.assertEqual(hard_issues(reply), [])

    def test_openai_chat_completion_shape(self) -> None:
        resp = openai_chat_completion_response("hi", model="debate-agent")
        self.assertEqual(resp["choices"][0]["message"]["content"], "hi")

    def test_samples_pass_hard_and_quality_checks(self) -> None:
        with mock.patch.dict(os.environ, {"DEBATE_AGENT_BACKEND": "template"}, clear=False):
            for case in SAMPLE_CASES:
                reply = generate_debate_reply({"topic": case.topic, "stance": case.stance, "opponent": case.opponent})
                self.assertEqual(hard_issues(reply), [], msg=reply)
                self.assertEqual(quality_issues(reply), [], msg=reply)

    def test_fuzz_pass_rate_hard_constraints(self) -> None:
        rng = random.Random(20260117)
        cases = 300
        passes = 0
        with mock.patch.dict(os.environ, {"DEBATE_AGENT_BACKEND": "template"}, clear=False):
            for _ in range(cases):
                payload = {
                    "topic": "".join(rng.choice("正反利弊监管创新效率成本公平") for _ in range(rng.randint(0, 240))),
                    "stance": rng.choice(["正方", "反方", "支持", "反对", "pro", "con", ""]),
                    "opponent": "".join(rng.choice("abcXYZ，。！？123中文观点论据反驳") for _ in range(rng.randint(0, 1200))),
                    "messages": rng.choice(
                        [
                            [],
                            [{"role": "user", "content": "对方说：" + "创新" * rng.randint(0, 50)}],
                            [{"role": "opponent", "content": "监管会扼杀创新"}],
                            [{"role": "assistant", "content": "上一轮发言"}],
                            [{"role": "user", "content": ""}],
                        ]
                    ),
                }
                reply = generate_debate_reply(payload)
                if not hard_issues(reply):
                    passes += 1
        pass_rate = passes / cases
        self.assertGreaterEqual(pass_rate, 1.0)

    def test_template_speed_under_load(self) -> None:
        with mock.patch.dict(os.environ, {"DEBATE_AGENT_BACKEND": "template"}, clear=False):
            start = time.perf_counter()
            for _ in range(500):
                _ = generate_debate_reply({"topic": "AI是否应监管", "stance": "反方", "opponent": "监管会扼杀创新"})
            elapsed = time.perf_counter() - start
        self.assertLess(elapsed, 2.0)

    def test_openai_url_mock_provider_for_ark_base_url(self) -> None:
        received: dict[str, object] = {}

        class MockArkHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length > 0 else b""
                received["path"] = self.path
                received["auth"] = self.headers.get("Authorization")
                received["body"] = raw
                reply = "我方认为应以证据与代价为准。" + ("论据" * 220)
                data = json.dumps(
                    {
                        "id": "mock",
                        "object": "chat.completion",
                        "created": 0,
                        "model": "mock",
                        "choices": [{"index": 0, "message": {"role": "assistant", "content": reply}, "finish_reason": "stop"}],
                    },
                    ensure_ascii=False,
                ).encode("utf-8")
                self.send_response(220)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format: str, *args: object) -> None:
                return

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), MockArkHandler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            port = httpd.server_address[1]
            base_url = f"http://127.0.0.1:{port}/api/v3"
            with mock.patch.dict(
                os.environ,
                {
                    "DEBATE_AGENT_BACKEND": "auto",
                    "ARK_API_KEY": "test-key",
                    "ARK_ENDPOINT_ID": "ep-test",
                    "ARK_BASE_URL": base_url,
                    "DEBATE_AGENT_TIMEOUT_S": "1.5",
                },
                clear=False,
            ):
                reply = generate_debate_reply({"messages": [{"role": "user", "content": "监管会扼杀创新"}]})
            self.assertTrue(reply)
            self.assertLessEqual(len(reply), 220)
            self.assertEqual(received.get("path"), "/api/v3/chat/completions")
            self.assertEqual(received.get("auth"), "Bearer test-key")
            body = received.get("body")
            self.assertIsInstance(body, (bytes, bytearray))
            req_obj = json.loads((body or b"{}").decode("utf-8", errors="replace"))
            self.assertEqual(req_obj.get("model"), "ep-test")
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2.0)

    def test_ark_doubao_seed_1_8_defaults_reasoning_effort_minimal(self) -> None:
        received: dict[str, object] = {}

        class MockArkHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length > 0 else b""
                received["path"] = self.path
                received["auth"] = self.headers.get("Authorization")
                received["body"] = raw
                data = json.dumps(
                    {
                        "id": "mock",
                        "object": "chat.completion",
                        "created": 0,
                        "model": "mock",
                        "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
                    },
                    ensure_ascii=False,
                ).encode("utf-8")
                self.send_response(220)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format: str, *args: object) -> None:
                return

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), MockArkHandler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            port = httpd.server_address[1]
            base_url = f"http://127.0.0.1:{port}/api/v3"
            with mock.patch.dict(
                os.environ,
                {
                    "DEBATE_AGENT_BACKEND": "auto",
                    "ARK_API_KEY": "test-key",
                    "ARK_ENDPOINT_ID": "doubao-seed-1-8-251228",
                    "ARK_BASE_URL": base_url,
                    "ARK_REASONING_EFFORT": "",
                    "DEBATE_AGENT_REASONING_EFFORT": "",
                    "DEBATE_AGENT_TIMEOUT_S": "1.5",
                },
                clear=False,
            ):
                reply = generate_debate_reply({"messages": [{"role": "user", "content": "hello"}]})
            self.assertTrue(reply)
            body = received.get("body")
            self.assertIsInstance(body, (bytes, bytearray))
            req_obj = json.loads((body or b"{}").decode("utf-8", errors="replace"))
            self.assertEqual(req_obj.get("model"), "doubao-seed-1-8-251228")
            self.assertEqual(req_obj.get("reasoning_effort"), "minimal")
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2.0)

    def test_openai_url_mock_provider_for_nvidia_base_url(self) -> None:
        received: dict[str, object] = {}

        class MockNvidiaHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length > 0 else b""
                received["path"] = self.path
                received["auth"] = self.headers.get("Authorization")
                received["body"] = raw
                reply = "我方认为应以证据与代价为准。" + ("论据" * 220)
                data = json.dumps(
                    {
                        "id": "mock",
                        "object": "chat.completion",
                        "created": 0,
                        "model": "mock",
                        "choices": [{"index": 0, "message": {"role": "assistant", "content": reply}, "finish_reason": "stop"}],
                    },
                    ensure_ascii=False,
                ).encode("utf-8")
                self.send_response(220)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format: str, *args: object) -> None:
                return

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), MockNvidiaHandler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            port = httpd.server_address[1]
            base_url = f"http://127.0.0.1:{port}/v1"
            with mock.patch.dict(
                os.environ,
                {
                    "DEBATE_AGENT_PROVIDER": "nvidia",
                    "DEBATE_AGENT_BACKEND": "auto",
                    "NVIDIA_API_KEY": "nvidia-test-key",
                    "NVIDIA_MODEL": "moonshotai/kimi-k2-instruct",
                    "NVIDIA_BASE_URL": base_url,
                    "DEBATE_AGENT_TIMEOUT_S": "1.5",
                },
                clear=False,
            ):
                reply = generate_debate_reply({"messages": [{"role": "user", "content": "给出反驳"}]})
            self.assertTrue(reply)
            self.assertLessEqual(len(reply), 220)
            self.assertEqual(received.get("path"), "/v1/chat/completions")
            self.assertEqual(received.get("auth"), "Bearer nvidia-test-key")
            body = received.get("body")
            self.assertIsInstance(body, (bytes, bytearray))
            req_obj = json.loads((body or b"{}").decode("utf-8", errors="replace"))
            self.assertEqual(req_obj.get("model"), "moonshotai/kimi-k2-instruct")
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2.0)

    def test_http_server_endpoints(self) -> None:
        with mock.patch.dict(os.environ, {"DEBATE_AGENT_BACKEND": "template"}, clear=False):
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), DebateAgentHandler)
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            try:
                port = httpd.server_address[1]
                base = f"http://127.0.0.1:{port}"

                with urllib.request.urlopen(f"{base}/health", timeout=2) as resp:
                    self.assertEqual(resp.status, 220)
                    self.assertIn("application/json", resp.headers.get("Content-Type", ""))

                data = json.dumps(
                    {"topic": "AI是否应监管", "stance": "反方", "opponent": "监管会扼杀创新"}, ensure_ascii=False
                ).encode("utf-8")
                req = urllib.request.Request(
                    f"{base}/respond",
                    data=data,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=2) as resp:
                    self.assertEqual(resp.status, 220)
                    self.assertIn("text/plain", resp.headers.get("Content-Type", ""))
                    body = resp.read().decode("utf-8", errors="replace")
                    self.assertLessEqual(len(body.strip()), 220)

                openai_req = urllib.request.Request(
                    f"{base}/v1/chat/completions",
                    data=json.dumps(
                        {"model": "debate-agent", "messages": [{"role": "user", "content": "AI监管会扼杀创新"}]}
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(openai_req, timeout=2) as resp:
                    self.assertEqual(resp.status, 220)
                    obj = json.loads(resp.read().decode("utf-8", errors="replace"))
                    content = obj["choices"][0]["message"]["content"]
                    self.assertLessEqual(len(content.strip()), 220)

                bad_req = urllib.request.Request(
                    f"{base}/respond",
                    data=b"not json",
                    headers={"Content-Type": "text/plain"},
                    method="POST",
                )
                with urllib.request.urlopen(bad_req, timeout=2) as resp:
                    body = resp.read().decode("utf-8", errors="replace")
                    self.assertTrue(body.strip())
                    self.assertLessEqual(len(body.strip()), 220)
            finally:
                httpd.shutdown()
                httpd.server_close()
                thread.join(timeout=2.0)


if __name__ == "__main__":
    unittest.main()
