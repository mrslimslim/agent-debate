from __future__ import annotations

import json
import sys
from typing import Any

from debate_agent import generate_debate_reply


def _read_stdin() -> Any:
    raw = sys.stdin.read()
    text = raw.strip()
    if not text:
        return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def main() -> None:
    payload = _read_stdin()
    reply = generate_debate_reply(payload)
    sys.stdout.write(reply)


if __name__ == "__main__":
    main()

