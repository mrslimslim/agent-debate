from __future__ import annotations

import argparse
import os
import random
import time

from debate_agent import generate_debate_reply
from debate_eval import SAMPLE_CASES, DebateCase, hard_issues, quality_issues


def _rand_case(rng: random.Random) -> DebateCase:
    topics = [
        "AI是否应被严格监管",
        "高校是否应取消绩点排名",
        "短视频是否应限制未成年人使用",
        "公共交通应否免费",
        "数据共享是否利大于弊",
        "应否全面推行无现金社会",
        "人工客服是否应被AI替代",
    ]
    stances = ["正方", "反方"]
    opponent_templates = [
        "这会扼杀创新，带来额外成本。",
        "这会导致不公平，损害弱势群体。",
        "这缺乏可执行性，最终流于形式。",
        "这短期有效但长期代价巨大。",
        "这只是口号，无法落地。",
    ]
    topic = rng.choice(topics)
    stance = rng.choice(stances)
    opponent = rng.choice(opponent_templates) + ("创新" * rng.randint(0, 30))
    return DebateCase(topic, stance, opponent)


def _pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def _parse_models(raw: str) -> list[str]:
    models = [m.strip() for m in (raw or "").split(",")]
    seen: set[str] = set()
    out: list[str] = []
    for model in models:
        if not model or model in seen:
            continue
        seen.add(model)
        out.append(model)
    return out


def _eval_one(
    *,
    cases: list[DebateCase],
    show_n: int,
    show_all: bool,
    show_failures_n: int,
) -> dict[str, object]:
    hard_ok = 0
    quality_ok = 0
    durations: list[float] = []
    failures: list[tuple[int, DebateCase, str, list[str], list[str]]] = []

    for i, case in enumerate(cases):
        payload = {"topic": case.topic, "stance": case.stance, "opponent": case.opponent}
        start = time.perf_counter()
        reply = generate_debate_reply(payload)
        duration = time.perf_counter() - start
        durations.append(duration)

        h = hard_issues(reply)
        q = quality_issues(reply)
        if not h:
            hard_ok += 1
        if not h and not q:
            quality_ok += 1
        if h or q:
            failures.append((i, case, reply, h, q))

        if show_all or i < show_n:
            print(f"\n#{i + 1} topic={case.topic} stance={case.stance}")
            print(f"opponent: {case.opponent}")
            print(f"reply({len(reply)}): {reply}")
            print(f"latency: {duration * 1000:.1f} ms")
            if h or q:
                print(f"issues: hard={h} quality={q}")

    durations_sorted = sorted(durations)
    total = len(cases)
    avg = sum(durations) / max(1, total)
    p95 = durations_sorted[int(0.95 * (total - 1))] if total else 0.0

    print(f"cases: {total}")
    print(f"hard pass rate (<=220/no-meta): {_pct(hard_ok / max(1, total))} ({hard_ok}/{total})")
    print(f"quality pass rate (heuristic):    {_pct(quality_ok / max(1, total))} ({quality_ok}/{total})")
    print(f"latency avg: {avg * 1000:.3f} ms")
    print(f"latency p95: {p95 * 1000:.3f} ms")
    printed = total if show_all else min(show_n, total)
    print(f"printed replies: {printed}/{total}")

    if failures and show_failures_n > 0:
        print(f"\nfirst {min(show_failures_n, len(failures))} failures:")
        for i, case, reply, h, q in failures[:show_failures_n]:
            print(f"- #{i + 1} topic={case.topic} stance={case.stance}")
            if h:
                print(f"  hard: {h}")
            if q:
                print(f"  quality: {q}")
            print(f"  reply({len(reply)}): {reply}")

    return {
        "total": total,
        "hard_ok": hard_ok,
        "quality_ok": quality_ok,
        "avg_ms": avg * 1000.0,
        "p95_ms": p95 * 1000.0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Debate agent evaluation (pass rate + latency).")
    parser.add_argument("--backend", default="template", choices=["template", "auto"], help="use template or model(auto)")
    parser.add_argument("--cases", type=int, default=100, help="number of cases to run")
    parser.add_argument("--seed", type=int, default=20260117, help="random seed")
    parser.add_argument("--model", default="", help="override single model id")
    parser.add_argument("--models", default="", help="comma-separated model ids to compare")
    parser.add_argument("--compare", action="store_true", help="compare models from DEBATE_AGENT_COMPARE_MODELS")
    parser.add_argument("--show", type=int, default=3, help="print first N replies (0 to disable)")
    parser.add_argument("--show-all", action="store_true", help="print all replies")
    parser.add_argument("--show-failures", type=int, default=3, help="print first N failures (0 to disable)")
    args = parser.parse_args()

    os.environ["DEBATE_AGENT_BACKEND"] = args.backend
    if args.model:
        os.environ["DEBATE_AGENT_MODEL"] = args.model

    rng = random.Random(args.seed)
    cases: list[DebateCase] = []
    while len(cases) < args.cases:
        if len(cases) < len(SAMPLE_CASES):
            cases.append(SAMPLE_CASES[len(cases)])
        else:
            cases.append(_rand_case(rng))

    show_n = max(0, int(args.show))
    show_failures_n = max(0, int(args.show_failures))

    compare_models: list[str] = []
    if args.compare:
        compare_models = _parse_models(os.getenv("DEBATE_AGENT_COMPARE_MODELS", ""))
        if not compare_models:
            print("DEBATE_AGENT_COMPARE_MODELS is empty; set it in .env or pass --models")
            return 2
    elif args.models:
        compare_models = _parse_models(args.models)

    if compare_models:
        print(f"compare models: {len(compare_models)}")
        if args.show_all:
            print("show: all replies (per model)")
        else:
            print(f"show: first {show_n} replies (per model) (use --show-all or --show N)")

        base_model = os.environ.get("DEBATE_AGENT_MODEL", "")
        results: list[tuple[str, dict[str, object]]] = []
        for model in compare_models:
            os.environ["DEBATE_AGENT_MODEL"] = model
            print(f"\n===== model: {model} =====")
            res = _eval_one(cases=cases, show_n=show_n, show_all=args.show_all, show_failures_n=show_failures_n)
            results.append((model, res))

        if base_model:
            os.environ["DEBATE_AGENT_MODEL"] = base_model

        print("\nsummary:")
        for model, res in results:
            total = int(res["total"])
            hard_ok = int(res["hard_ok"])
            quality_ok = int(res["quality_ok"])
            avg_ms = float(res["avg_ms"])
            p95_ms = float(res["p95_ms"])
            print(
                f"- {model}: hard {_pct(hard_ok / max(1, total))} quality {_pct(quality_ok / max(1, total))} avg {avg_ms:.1f}ms p95 {p95_ms:.1f}ms"
            )

        return 0 if all(int(r["hard_ok"]) == int(r["total"]) for _, r in results) else 1

    if args.show_all:
        print(f"show: all replies ({args.cases})")
    else:
        print(f"show: first {show_n} replies (use --show-all or --show N)")

    res = _eval_one(cases=cases, show_n=show_n, show_all=args.show_all, show_failures_n=show_failures_n)
    return 0 if int(res["hard_ok"]) == int(res["total"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
