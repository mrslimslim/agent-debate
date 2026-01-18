from __future__ import annotations

import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from debate_agent import generate_debate_reply, generate_debate_result, openai_chat_completion_response


def _cors_origin() -> str:
    return os.getenv("DEBATE_AGENT_CORS_ORIGIN", "*")


def _add_cors_headers(handler: BaseHTTPRequestHandler) -> None:
    handler.send_header("Access-Control-Allow-Origin", _cors_origin())
    handler.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
    handler.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
    handler.send_header("Access-Control-Max-Age", "86400")


def _read_json(handler: BaseHTTPRequestHandler) -> Any:
    length = int(handler.headers.get("Content-Length") or 0)
    raw = handler.rfile.read(length) if length > 0 else b""
    text = raw.decode("utf-8", errors="replace").strip()
    if not text:
        return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"text": text}


def _send_json(handler: BaseHTTPRequestHandler, payload: Any, status: int = 220) -> None:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    _add_cors_headers(handler)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


def _send_text(handler: BaseHTTPRequestHandler, text: str, status: int = 220) -> None:
    data = (text or "").encode("utf-8")
    handler.send_response(status)
    _add_cors_headers(handler)
    handler.send_header("Content-Type", "text/plain; charset=utf-8")
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


def _parse_models(raw: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"[,\n，]+", raw or "")]
    seen: set[str] = set()
    out: list[str] = []
    for model in parts:
        if not model or model in seen:
            continue
        seen.add(model)
        out.append(model)
    return out


def _ui_models() -> list[str]:
    candidates: list[str] = []
    for name in ("ARK_ENDPOINT_ID", "ARK_MODEL_ID"):
        value = os.getenv(name)
        if value and value.strip():
            candidates.append(f"ark:{value.strip()}")
            break
    if (os.getenv("ARK_API_KEY") or "").strip():
        candidates.append("ark:doubao-seed-1-8-251228")
    candidates.extend(_parse_models(os.getenv("DEBATE_AGENT_COMPARE_MODELS", "")))
    value = os.getenv("NVIDIA_MODEL")
    if value and value.strip():
        candidates.append(f"nvidia:{value.strip()}")
    value = os.getenv("DEBATE_AGENT_MODEL")
    if value and value.strip():
        candidates.append(value.strip())
    return _parse_models(",".join(candidates))


class DebateAgentHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _path(self) -> str:
        path = (self.path or "/").split("?", 1)[0].rstrip("/")
        return path if path else "/"

    def do_GET(self) -> None:
        path = self._path()
        if path in ("/", "/health"):
            _send_json(self, {"status": "ok"})
            return
        if path == "/ui/models":
            _send_json(self, {"models": _ui_models()})
            return
        if path == "/v1/models":
            _send_json(
                self,
                {
                    "object": "list",
                    "data": [{"id": "debate-agent", "object": "model"}],
                },
            )
            return
        _send_json(self, {"status": "ok"})

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        _add_cors_headers(self)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self) -> None:
        path = self._path()
        try:
            payload = _read_json(self)
        except Exception:
            payload = {}

        if path in ("/respond_json", "/debug/respond"):
            try:
                result = generate_debate_result(payload)
            except Exception:
                result = generate_debate_result({})
            _send_json(self, result)
            return

        if path in ("/v1/chat/completions", "/chat/completions"):
            try:
                reply = generate_debate_reply(payload)
                model = payload.get("model") if isinstance(payload, dict) else None
                model = model if isinstance(model, str) and model.strip() else "debate-agent"
                _send_json(self, openai_chat_completion_response(reply, model=model))
            except Exception:
                reply = generate_debate_reply({})
                _send_json(self, openai_chat_completion_response(reply, model="debate-agent"))
            return

        try:
            reply = generate_debate_reply(payload)
        except Exception:
            reply = generate_debate_reply({})
        if path in ("/respond", "/reply", "/debate"):
            _send_text(self, reply)
            return
        _send_json(self, {"reply": reply})

    def log_message(self, format: str, *args: Any) -> None:
        if os.getenv("DEBATE_AGENT_DEBUG"):
            super().log_message(format, *args)


def run() -> None:
    host = os.getenv("HOST", "0.0.0.0")
    port_raw = os.getenv("PORT", "8000")
    try:
        port = int(port_raw)
    except ValueError:
        port = 8000

    httpd = ThreadingHTTPServer((host, port), DebateAgentHandler)
    httpd.daemon_threads = True
    httpd.serve_forever()


if __name__ == "__main__":
    run()
