from __future__ import annotations

import json
import os
import re
import time
import uuid
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any


def _get_env(*names: str, default: str | None = None) -> str | None:
    for name in names:
        value = os.getenv(name)
        if value:
            return value
    return default


def _load_dotenv(path: str = ".env") -> None:
    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return

    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower().startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key or key.startswith("#"):
            continue
        if (value.startswith("'") and value.endswith("'")) or (value.startswith('"') and value.endswith('"')):
            value = value[1:-1]
        if key not in os.environ and value:
            os.environ[key] = value


_load_dotenv()
try:
    _load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))
except Exception:
    pass


def _clean_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"(?<=[\u4e00-\u9fff])[ \t]+(?=[\u4e00-\u9fff])", "", text)
    text = re.sub(r"[ \t]+([，。！？；：])", r"\1", text)
    text = re.sub(r"([，。！？；：])[ \t]+", r"\1", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _clip(text: str, max_len: int) -> str:
    text = _clean_text(text)
    if len(text) <= max_len:
        return text
    if max_len <= 1:
        return text[:max_len]
    return text[: max_len - 1].rstrip() + "…"


def enforce_char_limit(text: str, limit: int = 220) -> str:
    text = _clean_text(text)
    if not text:
        return ""
    if len(text) <= limit:
        return text

    shrink_rules: list[tuple[str, str]] = [
        (r"\s+", ""),
        (r"[，,]{2,}", "，"),
        (r"[。\.]{2,}", "。"),
        (r"[！!]{2,}", "！"),
        (r"[？?]{2,}", "？"),
        (r"^(总之|综上|最后|因此|所以|简言之|一句话)\s*[:：]?", ""),
        (r"(我认为|我方认为|我们认为|我们主张)", "我方认为"),
        (r"(非常|十分|特别|极其|尤其)", ""),
        (r"(其实|事实上|说到底|归根结底)", ""),
    ]
    for pattern, repl in shrink_rules:
        next_text = re.sub(pattern, repl, text)
        next_text = _clean_text(next_text)
        if next_text and len(next_text) <= limit:
            return next_text
        if next_text:
            text = next_text

    if len(text) <= limit:
        return text

    preferred_breaks = "。！？；"
    cut = limit
    last_break = -1
    for i, ch in enumerate(text[:limit]):
        if ch in preferred_breaks:
            last_break = i
    if last_break >= 20:
        cut = last_break + 1
    return text[:cut].rstrip("，,；;。.!！?？")


def _is_stance_pro(stance: str) -> bool | None:
    s = stance.strip().lower()
    if not s:
        return None
    pro = ("正方", "支持", "赞成", "同意", "pro", "yes", "for")
    con = ("反方", "反对", "不支持", "不同意", "con", "no", "against")
    if any(k in s for k in pro):
        return True
    if any(k in s for k in con):
        return False
    return None


def _extract_last_text(messages: list[dict[str, Any]] | None) -> str:
    if not messages:
        return ""
    for msg in reversed(messages):
        if not isinstance(msg, dict):
            continue
        content = msg.get("content")
        if isinstance(content, str) and content.strip():
            return content.strip()
    return ""


def _extract_opponent_text(messages: list[dict[str, Any]] | None) -> str:
    if not messages:
        return ""
    for msg in reversed(messages):
        if not isinstance(msg, dict):
            continue
        role = msg.get("role")
        content = msg.get("content")
        if isinstance(content, str) and content.strip() and role in ("user", "opponent"):
            return content.strip()
    return _extract_last_text(messages)


def _base_system_prompt(topic: str = "", stance: str = "") -> str:
    parts: list[str] = [
        "你是一位逻辑严密、言辞犀利的辩论赛选手。请针对给出的辩题进行发言，要求如下：",
"核心原则： 专注于逻辑推导与证据支撑。",
"内容结构：",
"明确立场： 开门见山亮明观点。",
"核心论证： 提供 2-3 个逻辑环环相扣的论据，并辅以极简的事例。",
"攻防转换： 若已有对手发言，请精准反驳其一点漏洞；若你是首位发言，请预判对手可能的一个攻击点并提前进行防御性反击。",
"结项升华： 用一句话总结并重申立场。",
"格式禁令： 严禁输出标题、前言、结束语、引号及任何 Markdown 格式（如加粗、列表符号、标题行）。仅输出纯文字正文。",
"篇幅限制： 字数必须在 200 字至 220 字之间。",
    ]
    if topic.strip():
        parts.append(f"辩题/话题：{_clip(topic, 80)}")
    if stance.strip():
        parts.append(f"我方立场：{_clip(stance, 40)}")
    return "\n".join(parts)


def _template_reply(topic: str, stance: str, opponent: str) -> str:
    topic = _clip(topic, 36)
    stance = _clip(stance, 40)
    opponent = _clip(opponent, 220)

    pro = _is_stance_pro(stance)
    if topic:
        if pro is True:
            opening = f"关于{topic}，我方主张更值得支持。"
        elif pro is False:
            opening = f"关于{topic}，我方主张应当谨慎甚至反对。"
        else:
            opening = f"关于{topic}，我方认为应以证据与代价为准。"
    else:
        opening = "我方认为判断应回到事实与代价。"

    rebut = "对方把问题简化为单一收益，却忽略了风险、外部性与可执行性。"
    if opponent:
        rebut = "对方的论证更多停留在口号，缺少可验证的机制与边界条件。"

    body = (
        f"{opening}"
        "第一，看结果：能否提升整体福祉而非制造新的不公。"
        "第二，看成本：短期便利不能掩盖长期治理代价。"
        "第三，看路径：用规则、透明与问责把收益落到现实。"
        f"{rebut}"
        "因此我方立场更稳健、更可持续。"
    )
    return enforce_char_limit(body, limit=_max_chars())


def _max_chars() -> int:
    raw = _get_env("DEBATE_AGENT_MAX_CHARS", "MAX_CHARS", default="220")
    try:
        value = int(raw or "220")
        return max(50, min(500, value))
    except ValueError:
        return 220


@dataclass(frozen=True)
class OpenAIConfig:
    provider: str
    api_key: str
    base_url: str
    model: str
    timeout_s: float


def _norm_provider(value: str | None) -> str:
    value = (value or "").strip().lower()
    return value or "auto"


def _openai_config(*, provider_override: str | None = None, model_override: str | None = None) -> OpenAIConfig | None:
    provider = _norm_provider(provider_override) if provider_override else _norm_provider(_get_env("DEBATE_AGENT_PROVIDER", default="auto"))
    model_override = (model_override or "").strip()

    if provider == "auto" and model_override:
        ark_key = _get_env("ARK_API_KEY")
        nvidia_key = _get_env("NVIDIA_API_KEY")
        openai_key = _get_env("OPENAI_API_KEY", "DEBATE_AGENT_OPENAI_API_KEY")
        if ark_key and nvidia_key and not openai_key:
            ark_model = (_get_env("ARK_ENDPOINT_ID", "ARK_MODEL_ID") or "").strip()
            provider = "ark" if ark_model and model_override == ark_model else "nvidia"

    provider_used = provider

    if provider in ("ark", "volces"):
        provider_used = "ark"
        api_key = _get_env("ARK_API_KEY", "DEBATE_AGENT_OPENAI_API_KEY", "OPENAI_API_KEY")
        if not api_key:
            return None
        base_url = _get_env(
            "ARK_BASE_URL",
            "DEBATE_AGENT_OPENAI_BASE_URL",
            "OPENAI_BASE_URL",
            default="https://ark.cn-beijing.volces.com/api/v3",
        ) or ""
        model = _get_env("ARK_ENDPOINT_ID", "ARK_MODEL_ID", "DEBATE_AGENT_MODEL", "OPENAI_MODEL") or ""
    elif provider in ("nvidia", "nv", "nim"):
        provider_used = "nvidia"
        api_key = _get_env("NVIDIA_API_KEY", "DEBATE_AGENT_OPENAI_API_KEY", "OPENAI_API_KEY")
        if not api_key:
            return None
        base_url = _get_env(
            "NVIDIA_BASE_URL",
            "DEBATE_AGENT_OPENAI_BASE_URL",
            "OPENAI_BASE_URL",
            default="https://integrate.api.nvidia.com/v1",
        ) or ""
        model = _get_env("DEBATE_AGENT_MODEL", "NVIDIA_MODEL", "OPENAI_MODEL", default="moonshotai/kimi-k2-instruct-0905") or ""
    elif provider in ("openai",):
        provider_used = "openai"
        api_key = _get_env("OPENAI_API_KEY", "DEBATE_AGENT_OPENAI_API_KEY")
        if not api_key:
            return None
        base_url = _get_env("OPENAI_BASE_URL", "DEBATE_AGENT_OPENAI_BASE_URL", default="https://api.openai.com/v1") or ""
        model = _get_env("DEBATE_AGENT_MODEL", "OPENAI_MODEL", default="gpt-4o-mini") or "gpt-4o-mini"
    else:
        api_key = _get_env("DEBATE_AGENT_OPENAI_API_KEY")
        if api_key:
            provider_used = "custom"
            base_url = _get_env("DEBATE_AGENT_OPENAI_BASE_URL", "OPENAI_BASE_URL", default="https://api.openai.com/v1") or ""
            model = _get_env("DEBATE_AGENT_MODEL", default="gpt-4o-mini") or "gpt-4o-mini"
        else:
            api_key = _get_env("OPENAI_API_KEY")
            if api_key:
                provider_used = "openai"
                base_url = _get_env("OPENAI_BASE_URL", "DEBATE_AGENT_OPENAI_BASE_URL", default="https://api.openai.com/v1") or ""
                model = _get_env("DEBATE_AGENT_MODEL", "OPENAI_MODEL", default="gpt-4o-mini") or "gpt-4o-mini"
            else:
                api_key = _get_env("ARK_API_KEY")
                if api_key:
                    provider_used = "ark"
                    base_url = _get_env(
                        "ARK_BASE_URL",
                        "DEBATE_AGENT_OPENAI_BASE_URL",
                        "OPENAI_BASE_URL",
                        default="https://ark.cn-beijing.volces.com/api/v3",
                    ) or ""
                    model = _get_env("ARK_ENDPOINT_ID", "ARK_MODEL_ID", "DEBATE_AGENT_MODEL", "OPENAI_MODEL") or ""
                else:
                    api_key = _get_env("NVIDIA_API_KEY")
                    if not api_key:
                        return None
                    provider_used = "nvidia"
                    base_url = _get_env(
                        "NVIDIA_BASE_URL",
                        "DEBATE_AGENT_OPENAI_BASE_URL",
                        "OPENAI_BASE_URL",
                        default="https://integrate.api.nvidia.com/v1",
                    ) or ""
                    model = _get_env(
                        "DEBATE_AGENT_MODEL",
                        "NVIDIA_MODEL",
                        "OPENAI_MODEL",
                        default="moonshotai/kimi-k2-instruct-0905",
                    ) or ""

    if model_override:
        model = model_override
    if not api_key or not model:
        return None
    if not re.match(r"^https?://", base_url.strip()):
        return None
    timeout_raw = _get_env("DEBATE_AGENT_TIMEOUT_S", default="3.8") or "3.8"
    try:
        timeout_s = float(timeout_raw)
    except ValueError:
        timeout_s = 3.8
    timeout_s = max(0.5, min(30.0, timeout_s))
    return OpenAIConfig(provider=provider_used, api_key=api_key, base_url=base_url, model=model, timeout_s=timeout_s)


def _openai_chat_completions_url(base_url: str) -> str:
    base_url = base_url.rstrip("/")
    for suffix in ("/v1", "/v2", "/v3", "/api/v1", "/api/v2", "/api/v3"):
        if base_url.endswith(suffix):
            return f"{base_url}/chat/completions"
    if base_url.endswith("/chat/completions"):
        return base_url
    return f"{base_url}/chat/completions"


def _extract_error_message(obj: Any) -> str:
    if not isinstance(obj, dict):
        return ""
    err = obj.get("error")
    if isinstance(err, dict):
        msg = err.get("message")
        if isinstance(msg, str) and msg.strip():
            return msg.strip()
        type_ = err.get("type")
        if isinstance(type_, str) and type_.strip():
            return type_.strip()
    msg = obj.get("message")
    if isinstance(msg, str) and msg.strip():
        return msg.strip()
    return ""


def _ark_reasoning_effort(config: OpenAIConfig) -> str | None:
    if config.provider != "ark":
        return None

    override = _get_env("ARK_REASONING_EFFORT", "DEBATE_AGENT_REASONING_EFFORT")
    if override:
        value = override.strip()
        if value.lower() in ("null", "none", "off"):
            return None
        return value

    model = (config.model or "").strip()
    if model == "doubao-seed-1-8-251228":
        return "minimal"
    return None


def _call_openai_chat_completions_ex(
    config: OpenAIConfig, messages: list[dict[str, Any]]
) -> tuple[str, str | None, str | None]:
    url = _openai_chat_completions_url(config.base_url)
    payload = {
        "model": config.model,
        "messages": messages,
        "temperature": 0.1,
        "max_tokens": 400,
        "stream": False,
    }
    reasoning_effort = _ark_reasoning_effort(config)
    if reasoning_effort:
        payload["reasoning_effort"] = reasoning_effort
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"Bearer {config.api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=config.timeout_s) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as e:
        try:
            raw = e.read()
        except Exception:
            raw = b""
        try:
            obj = json.loads(raw.decode("utf-8", errors="replace"))
            msg = _extract_error_message(obj) or raw.decode("utf-8", errors="replace").strip()
        except Exception:
            msg = raw.decode("utf-8", errors="replace").strip()
        msg = _clean_text(msg)[:400]
        return "", None, f"HTTP {getattr(e, 'code', 'error')}: {msg or 'request failed'}"
    except (urllib.error.URLError, TimeoutError) as e:
        reason = getattr(e, "reason", "") or str(e)
        reason = _clean_text(str(reason))[:220]
        return "", None, f"network error: {reason or 'request failed'}"

    try:
        obj = json.loads(raw.decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        text = raw.decode("utf-8", errors="replace").strip()
        return "", None, f"bad json: {text[:220]}"

    try:
        content = obj["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        msg = _extract_error_message(obj)
        return "", obj.get("model") if isinstance(obj.get("model"), str) else None, msg or "bad response shape"
    if not isinstance(content, str):
        return "", obj.get("model") if isinstance(obj.get("model"), str) else None, "content not string"
    return content.strip(), obj.get("model") if isinstance(obj.get("model"), str) else None, None


def _call_openai_chat_completions(config: OpenAIConfig, messages: list[dict[str, Any]]) -> str:
    content, _resp_model, _err = _call_openai_chat_completions_ex(config, messages)
    return content


def generate_debate_result(payload: Any) -> dict[str, Any]:
    started = time.perf_counter()
    topic = ""
    stance = ""
    messages: list[dict[str, Any]] = []
    opponent = ""
    provider_override: str | None = None
    model_override: str | None = None

    if isinstance(payload, dict):
        if isinstance(payload.get("topic"), str):
            topic = payload["topic"]
        if isinstance(payload.get("stance"), str):
            stance = payload["stance"]
        if isinstance(payload.get("opponent"), str):
            opponent = payload["opponent"]
        if isinstance(payload.get("text"), str) and not opponent:
            opponent = payload["text"]
        if isinstance(payload.get("prompt"), str) and not opponent:
            opponent = payload["prompt"]
        raw_messages = payload.get("messages") or payload.get("history") or []
        if isinstance(raw_messages, list):
            messages = [m for m in raw_messages if isinstance(m, dict)]
        if isinstance(payload.get("provider"), str):
            provider_override = payload.get("provider")
        if isinstance(payload.get("model"), str):
            candidate = payload.get("model", "").strip()
            if candidate and candidate not in ("debate-agent",):
                model_override = candidate
    elif isinstance(payload, str):
        opponent = payload

    if not opponent:
        opponent = _extract_opponent_text(messages)

    topic = _clip(topic, 220)
    stance = _clip(stance, 80)
    opponent = _clip(opponent, 1200)

    limit = _max_chars()
    backend = (_get_env("DEBATE_AGENT_BACKEND", "DEBATE_AGENT_MODE", default="auto") or "auto").lower()

    if backend in ("template", "rule", "rules", "offline"):
        reply = _template_reply(topic, stance, opponent)
        return {
            "reply": reply,
            "backend": "template",
            "provider": None,
            "model": model_override,
            "response_model": None,
            "base_url": None,
            "error": None,
            "chars": len(reply),
            "total_ms": (time.perf_counter() - started) * 1000.0,
        }

    config = _openai_config(provider_override=provider_override, model_override=model_override)
    if not config:
        reply = _template_reply(topic, stance, opponent)
        return {
            "reply": reply,
            "backend": "template",
            "provider": None,
            "model": model_override,
            "response_model": None,
            "base_url": None,
            "error": "no model config (check API key/base url/provider)",
            "chars": len(reply),
            "total_ms": (time.perf_counter() - started) * 1000.0,
        }

    sys_prompt = _base_system_prompt(topic=topic, stance=stance)
    non_system: list[dict[str, Any]] = []
    for msg in messages[-12:]:
        role = msg.get("role")
        content = msg.get("content")
        if not isinstance(content, str) or not content.strip():
            continue
        if role == "system":
            continue
        if role not in ("user", "assistant", "tool", "developer", "opponent"):
            role = "user"
        if role == "opponent":
            role = "user"
        non_system.append({"role": role, "content": content.strip()})

    if not non_system or non_system[-1]["role"] != "user":
        prompt = opponent.strip() if opponent.strip() else "请给出我方下一轮辩论发言。"
        non_system.append({"role": "user", "content": prompt})

    llm_messages = [{"role": "system", "content": sys_prompt}, *non_system]
    llm_started = time.perf_counter()
    content, response_model, err = _call_openai_chat_completions_ex(config, llm_messages)
    llm_ms = (time.perf_counter() - llm_started) * 1000.0

    if content:
        final = enforce_char_limit(content, limit=limit)
        if final:
            return {
                "reply": final,
                "backend": "llm",
                "provider": config.provider,
                "model": config.model,
                "response_model": response_model,
                "base_url": config.base_url,
                "error": None,
                "chars": len(final),
                "llm_ms": llm_ms,
                "total_ms": (time.perf_counter() - started) * 1000.0,
            }

    reply = _template_reply(topic, stance, opponent)
    return {
        "reply": reply,
        "backend": "template",
        "provider": config.provider,
        "model": config.model,
        "response_model": response_model,
        "base_url": config.base_url,
        "error": err or "empty model reply",
        "chars": len(reply),
        "llm_ms": llm_ms,
        "total_ms": (time.perf_counter() - started) * 1000.0,
    }


def generate_debate_reply(payload: Any) -> str:
    topic = ""
    stance = ""
    messages: list[dict[str, Any]] = []
    opponent = ""
    provider_override: str | None = None
    model_override: str | None = None

    if isinstance(payload, dict):
        if isinstance(payload.get("topic"), str):
            topic = payload["topic"]
        if isinstance(payload.get("stance"), str):
            stance = payload["stance"]
        if isinstance(payload.get("opponent"), str):
            opponent = payload["opponent"]
        if isinstance(payload.get("text"), str) and not opponent:
            opponent = payload["text"]
        if isinstance(payload.get("prompt"), str) and not opponent:
            opponent = payload["prompt"]
        raw_messages = payload.get("messages") or payload.get("history") or []
        if isinstance(raw_messages, list):
            messages = [m for m in raw_messages if isinstance(m, dict)]
        if isinstance(payload.get("provider"), str):
            provider_override = payload.get("provider")
        if isinstance(payload.get("model"), str):
            candidate = payload.get("model", "").strip()
            if candidate and candidate not in ("debate-agent",):
                model_override = candidate
    elif isinstance(payload, str):
        opponent = payload

    if not opponent:
        opponent = _extract_opponent_text(messages)

    topic = _clip(topic, 220)
    stance = _clip(stance, 80)
    opponent = _clip(opponent, 1200)

    limit = _max_chars()
    backend = (_get_env("DEBATE_AGENT_BACKEND", "DEBATE_AGENT_MODE", default="auto") or "auto").lower()
    if backend in ("template", "rule", "rules", "offline"):
        return _template_reply(topic, stance, opponent)

    config = _openai_config(provider_override=provider_override, model_override=model_override)
    if not config:
        return _template_reply(topic, stance, opponent)

    sys_prompt = _base_system_prompt(topic=topic, stance=stance)

    non_system: list[dict[str, Any]] = []
    for msg in messages[-12:]:
        role = msg.get("role")
        content = msg.get("content")
        if not isinstance(content, str) or not content.strip():
            continue
        if role == "system":
            continue
        if role not in ("user", "assistant", "tool", "developer", "opponent"):
            role = "user"
        if role == "opponent":
            role = "user"
        non_system.append({"role": role, "content": content.strip()})

    if not non_system or non_system[-1]["role"] != "user":
        prompt = opponent.strip() if opponent.strip() else "请给出我方下一轮辩论发言。"
        non_system.append({"role": "user", "content": prompt})

    llm_messages = [{"role": "system", "content": sys_prompt}, *non_system]
    try:
        reply = _call_openai_chat_completions(config, llm_messages)
    except Exception:
        reply = ""
    if not reply:
        return _template_reply(topic, stance, opponent)

    reply = enforce_char_limit(reply, limit=limit)
    if reply:
        return reply
    return _template_reply(topic, stance, opponent)


def openai_chat_completion_response(reply: str, model: str = "debate-agent") -> dict[str, Any]:
    return {
        "id": f"chatcmpl-{uuid.uuid4().hex}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": reply},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }
