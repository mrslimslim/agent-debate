from __future__ import annotations

import json
import os
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from debate_agent import generate_debate_result


def _now_rfc3339() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _clean_str(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _parse_int(value: Any, default: int) -> int:
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return default
    return default


def _read_json(handler: BaseHTTPRequestHandler) -> dict[str, Any] | None:
    length_raw = handler.headers.get("Content-Length") or "0"
    try:
        length = int(length_raw)
    except ValueError:
        length = 0
    raw = handler.rfile.read(length) if length > 0 else b""
    if not raw.strip():
        return {}
    try:
        obj = json.loads(raw.decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else {}


def _send_json(handler: BaseHTTPRequestHandler, payload: Any, *, status: int = 200) -> None:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


def _send_text(handler: BaseHTTPRequestHandler, text: str, *, status: int = 200, content_type: str = "text/plain; charset=utf-8") -> None:
    data = (text or "").encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


def _send_problem(
    handler: BaseHTTPRequestHandler,
    *,
    status: int,
    type_uri: str,
    title: str,
    detail: str,
    extensions: dict[str, Any] | None = None,
) -> None:
    payload: dict[str, Any] = {
        "type": type_uri or "about:blank",
        "title": title or "Error",
        "status": status,
        "detail": detail or "",
        "timestamp": _now_rfc3339(),
    }
    if extensions:
        payload.update(extensions)
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/problem+json; charset=utf-8")
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


_A2A_ERROR_MAP: dict[str, tuple[int, str, str]] = {
    "TaskNotFoundError": (404, "https://a2a-protocol.org/errors/task-not-found", "Task Not Found"),
    "TaskNotCancelableError": (409, "https://a2a-protocol.org/errors/task-not-cancelable", "Task Not Cancelable"),
    "PushNotificationNotSupportedError": (
        400,
        "https://a2a-protocol.org/errors/push-notification-not-supported",
        "Push Notification Not Supported",
    ),
    "UnsupportedOperationError": (400, "https://a2a-protocol.org/errors/unsupported-operation", "Unsupported Operation"),
    "ContentTypeNotSupportedError": (
        415,
        "https://a2a-protocol.org/errors/content-type-not-supported",
        "Content Type Not Supported",
    ),
    "InvalidAgentResponseError": (502, "https://a2a-protocol.org/errors/invalid-agent-response", "Invalid Agent Response"),
    "ExtendedAgentCardNotConfiguredError": (
        400,
        "https://a2a-protocol.org/errors/extended-agent-card-not-configured",
        "Extended Agent Card Not Configured",
    ),
    "ExtensionSupportRequiredError": (
        400,
        "https://a2a-protocol.org/errors/extension-support-required",
        "Extension Support Required",
    ),
    "VersionNotSupportedError": (400, "https://a2a-protocol.org/errors/version-not-supported", "Version Not Supported"),
}


def _send_a2a_error(handler: BaseHTTPRequestHandler, error_name: str, detail: str, **extensions: Any) -> None:
    status, type_uri, title = _A2A_ERROR_MAP.get(error_name, (400, "about:blank", "Bad Request"))
    _send_problem(handler, status=status, type_uri=type_uri, title=title, detail=detail, extensions=extensions or None)


def _supported_a2a_versions() -> list[str]:
    raw = os.getenv("A2A_PROTOCOL_VERSIONS", "1.0,0.3")
    versions: list[str] = []
    seen: set[str] = set()
    for part in raw.replace("\n", ",").split(","):
        value = part.strip()
        if not value or value in seen:
            continue
        seen.add(value)
        versions.append(value)
    return versions or ["1.0"]


def _check_a2a_version(handler: BaseHTTPRequestHandler) -> bool:
    header = _clean_str(handler.headers.get("A2A-Version"))
    if not header:
        return True
    supported = _supported_a2a_versions()
    if header in supported:
        return True
    _send_a2a_error(
        handler,
        "VersionNotSupportedError",
        f"Unsupported A2A-Version: {header}",
        supportedVersions=supported,
    )
    return False


def _public_base_url() -> str:
    override = _clean_str(os.getenv("A2A_PUBLIC_URL"))
    if override:
        return override.rstrip("/") + "/"
    host = _clean_str(os.getenv("HOST")) or "0.0.0.0"
    port_raw = _clean_str(os.getenv("PORT")) or "8000"
    try:
        port = int(port_raw)
    except ValueError:
        port = 8000
    if host in ("0.0.0.0", "127.0.0.1", "localhost"):
        host = "localhost"
    return f"http://{host}:{port}/"


def _agent_card() -> dict[str, Any]:
    base_url = _public_base_url()
    name = _clean_str(os.getenv("A2A_AGENT_NAME")) or "debate-agent"
    description = _clean_str(os.getenv("A2A_AGENT_DESCRIPTION")) or "A debate reply agent backed by moonshotai/kimi-k2-instruct-0905 (via NVIDIA integrate)."
    documentation_url = _clean_str(os.getenv("A2A_AGENT_DOCUMENTATION_URL")) or f"{base_url}docs"

    return {
        "protocolVersions": _supported_a2a_versions(),
        "name": name,
        "description": description,
        "supportedInterfaces": [{"protocolBinding": "HTTP+JSON", "url": base_url}],
        "provider": {
            "organization": _clean_str(os.getenv("A2A_AGENT_PROVIDER_ORG")) or "local",
            "url": _clean_str(os.getenv("A2A_AGENT_PROVIDER_URL")) or "",
        },
        "version": _clean_str(os.getenv("A2A_AGENT_VERSION")) or "1.0.0",
        "documentationUrl": documentation_url,
        "capabilities": {
            "streaming": True,
            "pushNotifications": False,
            "extendedAgentCard": False,
            "stateTransitionHistory": False,
            "extensions": [],
        },
        "securitySchemes": {},
        "security": [],
        "defaultInputModes": ["text/plain", "application/json"],
        "defaultOutputModes": ["text/plain"],
        "skills": [
            {
                "id": "debate.reply",
                "name": "Debate Reply",
                "description": "Generate a concise debate reply (200-220 Chinese characters) for a given topic/stance/opponent.",
                "tags": ["debate", "argument", "rebuttal", "short"],
                "examples": [
                    "给我一段反方发言：AI 是否应监管？对方说监管会扼杀创新。",
                    "{\"topic\":\"AI是否应监管\",\"stance\":\"反方\",\"opponent\":\"监管会扼杀创新\"}",
                ],
                "inputModes": ["text/plain", "application/json"],
                "outputModes": ["text/plain"],
            }
        ],
    }


def _load_docs() -> str:
    doc_path = _clean_str(os.getenv("A2A_DOC_PATH")) or "A2A_INTEGRATION.md"
    try:
        with open(doc_path, "r", encoding="utf-8") as f:
            return f.read()
    except OSError:
        return f"Docs not found: {doc_path}\n"


def _a2a_text_from_parts(parts: list[dict[str, Any]]) -> str:
    chunks: list[str] = []
    for part in parts:
        text = part.get("text")
        if isinstance(text, str) and text.strip():
            chunks.append(text.strip())
    return "\n".join(chunks).strip()


def _a2a_struct_from_parts(parts: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for part in parts:
        data_part = part.get("data")
        if not isinstance(data_part, dict):
            continue
        data = data_part.get("data")
        if isinstance(data, dict):
            out.update(data)
    return out


def _contains_file_parts(parts: list[dict[str, Any]]) -> bool:
    for part in parts:
        if isinstance(part, dict) and part.get("file") is not None:
            return True
    return False


def _openai_messages_from_a2a_history(history: list[dict[str, Any]], *, max_messages: int) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for msg in history[-max_messages:]:
        if not isinstance(msg, dict):
            continue
        role = msg.get("role")
        parts = msg.get("parts")
        if not isinstance(parts, list):
            continue
        content = _a2a_text_from_parts([p for p in parts if isinstance(p, dict)])
        if not content:
            continue
        if role == "ROLE_AGENT":
            out.append({"role": "assistant", "content": content})
        else:
            out.append({"role": "user", "content": content})
    return out


@dataclass
class _StoredTask:
    created_at_s: float
    task: dict[str, Any]


_LOCK = threading.Lock()
_TASKS: dict[str, _StoredTask] = {}
_CONTEXT_HISTORY: dict[str, list[dict[str, Any]]] = {}


def _purge_if_needed() -> None:
    max_tasks = _parse_int(os.getenv("A2A_MAX_TASKS"), 2000)
    ttl_s = float(_parse_int(os.getenv("A2A_TASK_TTL_S"), 3600))
    now = time.time()
    with _LOCK:
        expired = [task_id for task_id, stored in _TASKS.items() if now - stored.created_at_s > ttl_s]
        for task_id in expired:
            _TASKS.pop(task_id, None)
        if len(_TASKS) <= max_tasks:
            return
        # Drop oldest tasks first.
        ordered = sorted(_TASKS.items(), key=lambda kv: kv[1].created_at_s)
        for task_id, _stored in ordered[: max(0, len(_TASKS) - max_tasks)]:
            _TASKS.pop(task_id, None)


def _task_terminal_state(state: str) -> bool:
    return state in ("TASK_STATE_COMPLETED", "TASK_STATE_FAILED", "TASK_STATE_CANCELLED", "TASK_STATE_REJECTED")


class A2AHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _parsed(self) -> tuple[str, dict[str, list[str]]]:
        parsed = urlparse(self.path or "/")
        path = parsed.path.rstrip("/") or "/"
        return path, parse_qs(parsed.query or "", keep_blank_values=True)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,DELETE,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, A2A-Version, A2A-Extensions")
        self.send_header("Access-Control-Max-Age", "86400")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        path, query = self._parsed()
        if path in ("/health", "/"):
            _send_json(self, {"status": "ok"}, status=200)
            return

        if path == "/docs":
            _send_text(self, _load_docs(), status=200, content_type="text/markdown; charset=utf-8")
            return

        if path == "/.well-known/agent-card.json":
            if not _check_a2a_version(self):
                return
            _send_json(self, _agent_card(), status=200)
            return

        if path == "/v1/extendedAgentCard":
            if not _check_a2a_version(self):
                return
            _send_a2a_error(self, "ExtendedAgentCardNotConfiguredError", "Extended Agent Card is not configured.")
            return

        if path.startswith("/v1/tasks/"):
            if not _check_a2a_version(self):
                return
            task_id = path[len("/v1/tasks/") :]
            if not task_id:
                _send_problem(self, status=404, type_uri="about:blank", title="Not Found", detail="Task not found")
                return
            history_len = _parse_int((query.get("historyLength") or [""])[0], 0)
            with _LOCK:
                stored = _TASKS.get(task_id)
            if not stored:
                _send_a2a_error(self, "TaskNotFoundError", "The specified task ID does not exist.", taskId=task_id)
                return
            task = json.loads(json.dumps(stored.task, ensure_ascii=False))
            if history_len > 0 and isinstance(task.get("history"), list):
                task["history"] = task["history"][-history_len:]
            _send_json(self, task, status=200)
            return

        if path == "/v1/tasks":
            if not _check_a2a_version(self):
                return
            context_id = _clean_str((query.get("contextId") or [""])[0])
            page_size = _parse_int((query.get("pageSize") or ["50"])[0], 50)
            page_size = max(1, min(100, page_size))
            page_token = _clean_str((query.get("pageToken") or ["0"])[0]) or "0"
            include_artifacts = _clean_str((query.get("includeArtifacts") or ["false"])[0]).lower() == "true"
            history_len = _parse_int((query.get("historyLength") or ["0"])[0], 0)
            try:
                offset = int(page_token)
            except ValueError:
                offset = 0
            with _LOCK:
                tasks = [stored.task for stored in _TASKS.values()]
            if context_id:
                tasks = [t for t in tasks if t.get("contextId") == context_id]
            tasks = sorted(tasks, key=lambda t: _clean_str(t.get("status", {}).get("timestamp")), reverse=True)
            total = len(tasks)
            page = tasks[offset : offset + page_size]

            normalized: list[dict[str, Any]] = []
            for t in page:
                item = json.loads(json.dumps(t, ensure_ascii=False))
                if not include_artifacts:
                    item.pop("artifacts", None)
                if history_len > 0 and isinstance(item.get("history"), list):
                    item["history"] = item["history"][-history_len:]
                normalized.append(item)

            next_token = str(offset + page_size) if offset + page_size < total else ""
            _send_json(
                self,
                {
                    "tasks": normalized,
                    "totalSize": total,
                    "pageSize": page_size,
                    "nextPageToken": next_token,
                },
                status=200,
            )
            return

        _send_problem(self, status=404, type_uri="about:blank", title="Not Found", detail="Not Found")

    def do_POST(self) -> None:
        path, query = self._parsed()

        if path == "/v1/message:send":
            self._handle_send_message(stream=False)
            return
        if path == "/v1/message:stream":
            self._handle_send_message(stream=True)
            return

        if path.startswith("/v1/tasks/") and path.endswith(":cancel"):
            if not _check_a2a_version(self):
                return
            task_id = path[len("/v1/tasks/") : -len(":cancel")]
            self._handle_cancel_task(task_id)
            return

        if path.startswith("/v1/tasks/") and path.endswith(":subscribe"):
            if not _check_a2a_version(self):
                return
            task_id = path[len("/v1/tasks/") : -len(":subscribe")]
            self._handle_subscribe_task(task_id)
            return

        if "/pushNotificationConfigs" in path:
            if not _check_a2a_version(self):
                return
            _send_a2a_error(
                self,
                "PushNotificationNotSupportedError",
                "This agent does not support push notifications.",
            )
            return

        _send_problem(self, status=404, type_uri="about:blank", title="Not Found", detail="Not Found")

    def do_DELETE(self) -> None:
        path, _query = self._parsed()
        if "/pushNotificationConfigs" in path:
            if not _check_a2a_version(self):
                return
            _send_a2a_error(
                self,
                "PushNotificationNotSupportedError",
                "This agent does not support push notifications.",
            )
            return
        _send_problem(self, status=404, type_uri="about:blank", title="Not Found", detail="Not Found")

    def _handle_cancel_task(self, task_id: str) -> None:
        task_id = _clean_str(task_id)
        if not task_id:
            _send_a2a_error(self, "TaskNotFoundError", "Missing task id.")
            return
        with _LOCK:
            stored = _TASKS.get(task_id)
        if not stored:
            _send_a2a_error(self, "TaskNotFoundError", "The specified task ID does not exist.", taskId=task_id)
            return
        state = _clean_str((stored.task.get("status") or {}).get("state"))
        if _task_terminal_state(state):
            _send_a2a_error(self, "TaskNotCancelableError", "Task is already in a terminal state.", taskId=task_id, state=state)
            return
        now = _now_rfc3339()
        with _LOCK:
            stored.task["status"] = {"state": "TASK_STATE_CANCELLED", "timestamp": now}
        _send_json(self, stored.task, status=200)

    def _handle_subscribe_task(self, task_id: str) -> None:
        task_id = _clean_str(task_id)
        if not task_id:
            _send_a2a_error(self, "TaskNotFoundError", "Missing task id.")
            return
        with _LOCK:
            stored = _TASKS.get(task_id)
        if not stored:
            _send_a2a_error(self, "TaskNotFoundError", "The specified task ID does not exist.", taskId=task_id)
            return
        state = _clean_str((stored.task.get("status") or {}).get("state"))
        if _task_terminal_state(state):
            _send_a2a_error(
                self,
                "UnsupportedOperationError",
                "Cannot subscribe to a terminal task.",
                taskId=task_id,
                state=state,
            )
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        # Minimal implementation: send one status update snapshot, then close.
        event = {
            "statusUpdate": {
                "taskId": task_id,
                "contextId": stored.task.get("contextId"),
                "status": stored.task.get("status"),
                "final": _task_terminal_state(state),
            }
        }
        self._write_sse(event)

    def _write_sse(self, obj: dict[str, Any]) -> None:
        data = json.dumps(obj, ensure_ascii=False)
        payload = f"data: {data}\n\n".encode("utf-8")
        self.wfile.write(payload)
        try:
            self.wfile.flush()
        except Exception:
            pass

    def _handle_send_message(self, *, stream: bool) -> None:
        if not _check_a2a_version(self):
            return
        req = _read_json(self)
        if req is None:
            _send_problem(self, status=400, type_uri="about:blank", title="Bad Request", detail="Invalid JSON body.")
            return

        message = req.get("message")
        if not isinstance(message, dict):
            _send_problem(self, status=400, type_uri="about:blank", title="Bad Request", detail="Missing 'message'.")
            return

        parts = message.get("parts") or []
        if not isinstance(parts, list):
            _send_problem(self, status=400, type_uri="about:blank", title="Bad Request", detail="'message.parts' must be a list.")
            return
        parts = [p for p in parts if isinstance(p, dict)]

        if _contains_file_parts(parts):
            _send_a2a_error(self, "ContentTypeNotSupportedError", "File parts are not supported by this agent.")
            return

        text = _a2a_text_from_parts(parts)
        struct_payload = _a2a_struct_from_parts(parts)
        if not text and not struct_payload:
            _send_problem(self, status=400, type_uri="about:blank", title="Bad Request", detail="Message parts are empty.")
            return

        context_id = _clean_str(message.get("contextId")) or str(uuid.uuid4())
        user_message_id = _clean_str(message.get("messageId")) or str(uuid.uuid4())

        configuration = req.get("configuration") if isinstance(req.get("configuration"), dict) else {}
        history_len = _parse_int(configuration.get("historyLength"), 12)
        history_len = max(0, min(50, history_len))

        with _LOCK:
            context_history = list(_CONTEXT_HISTORY.get(context_id, []))
        openai_history = _openai_messages_from_a2a_history(context_history, max_messages=history_len)

        debate_payload: dict[str, Any] = {}
        if struct_payload:
            debate_payload.update(struct_payload)
        if text and not isinstance(debate_payload.get("opponent"), str):
            debate_payload["opponent"] = text
        if openai_history:
            debate_payload["messages"] = openai_history + [{"role": "user", "content": text or json.dumps(struct_payload, ensure_ascii=False)}]

        metadata = req.get("metadata") if isinstance(req.get("metadata"), dict) else {}
        provider_override = _clean_str(metadata.get("provider"))
        model_override = _clean_str(metadata.get("model"))
        if provider_override:
            debate_payload["provider"] = provider_override
        if model_override:
            debate_payload["model"] = model_override

        task_id = str(uuid.uuid4())
        user_message = {
            "messageId": user_message_id,
            "role": "ROLE_USER",
            "parts": parts if parts else ([{"text": text}] if text else [{"data": {"data": struct_payload}}]),
            "contextId": context_id,
            "taskId": task_id,
        }

        if stream:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()

            working_task = {
                "id": task_id,
                "contextId": context_id,
                "status": {"state": "TASK_STATE_WORKING", "timestamp": _now_rfc3339()},
                "history": [user_message],
                "artifacts": [],
            }
            self._write_sse({"task": working_task})

        started = time.perf_counter()
        result = generate_debate_result(debate_payload)
        reply = _clean_str(result.get("reply"))
        if not reply:
            _send_a2a_error(self, "InvalidAgentResponseError", "Agent returned empty reply.")
            return

        now = _now_rfc3339()
        agent_message = {
            "messageId": str(uuid.uuid4()),
            "role": "ROLE_AGENT",
            "parts": [{"text": reply}],
            "contextId": context_id,
            "taskId": task_id,
            "referenceTaskIds": [],
        }
        artifact = {
            "artifactId": str(uuid.uuid4()),
            "name": "reply",
            "description": "Debate reply",
            "parts": [{"text": reply}],
            "metadata": {
                "backend": result.get("backend"),
                "provider": result.get("provider"),
                "model": result.get("model"),
                "response_model": result.get("response_model"),
                "base_url": result.get("base_url"),
                "error": result.get("error"),
                "llm_ms": result.get("llm_ms"),
                "total_ms": result.get("total_ms"),
            },
        }
        task = {
            "id": task_id,
            "contextId": context_id,
            "status": {"state": "TASK_STATE_COMPLETED", "timestamp": now},
            "history": [user_message, agent_message],
            "artifacts": [artifact],
            "metadata": {
                "processing_ms": int((time.perf_counter() - started) * 1000),
                "backend": result.get("backend"),
                "provider": result.get("provider"),
                "model": result.get("model"),
                "response_model": result.get("response_model"),
                "base_url": result.get("base_url"),
                "error": result.get("error"),
            },
        }

        with _LOCK:
            _TASKS[task_id] = _StoredTask(created_at_s=time.time(), task=task)
            _CONTEXT_HISTORY.setdefault(context_id, []).extend([user_message, agent_message])
        _purge_if_needed()

        if stream:
            self._write_sse(
                {
                    "artifactUpdate": {
                        "taskId": task_id,
                        "contextId": context_id,
                        "artifact": artifact,
                        "append": False,
                        "lastChunk": True,
                    }
                }
            )
            self._write_sse(
                {
                    "statusUpdate": {
                        "taskId": task_id,
                        "contextId": context_id,
                        "status": task.get("status"),
                        "final": True,
                    }
                }
            )
            return

        _send_json(self, {"task": task}, status=200)

    def log_message(self, format: str, *args: Any) -> None:
        if _clean_str(os.getenv("A2A_DEBUG")):
            super().log_message(format, *args)


def run() -> None:
    host = _clean_str(os.getenv("HOST")) or "0.0.0.0"
    port_raw = _clean_str(os.getenv("PORT")) or "8000"
    try:
        port = int(port_raw)
    except ValueError:
        port = 8000
    httpd = ThreadingHTTPServer((host, port), A2AHandler)
    httpd.daemon_threads = True
    httpd.serve_forever()


if __name__ == "__main__":
    run()
