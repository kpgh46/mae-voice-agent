#!/usr/bin/env python3
"""Run the eval suite against the most recent result file for each scenario.

Usage:
    python tools/eval/run_suite.py

Scans tools/test_bot/results/ for the latest result file per scenario,
runs evaluate.evaluate_result() on each, then prints a summary table and
aggregate statistics.
"""

import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from tools.eval.evaluate import evaluate_result
from tools.eval.expected import EXPECTED

RESULTS_DIR = Path(__file__).parent.parent / "test_bot" / "results"

_SCENARIOS = [
    "pending_pickup",
    "happy_path_no_freight",
    "transfer_complete",
    "ambiguous_pickup",
    "pickup_not_found",
    "wrong_shipper",
    "off_script",
    "follow_up_questions",
    "follow_up_transfer",
]


def _find_latest(scenario: str) -> Path | None:
    files = sorted(RESULTS_DIR.glob(f"{scenario}_????????_??????.json"))
    return files[-1] if files else None


def _fmt_score(score: tuple | None) -> str:
    if score is None:
        return "-"
    p, t = score
    return f"{p}/{t}"


def main() -> None:
    rows = []
    scorecard_blocks: list[str] = []
    for scenario in _SCENARIOS:
        result_path = _find_latest(scenario)
        if result_path is None:
            rows.append({
                "scenario": scenario,
                "missing": True,
            })
            scorecard_blocks.append(f"Scenario: {scenario}\n  NO RESULT FILE")
            continue
        summary = evaluate_result(str(result_path), verbose=False)
        if summary is None:
            rows.append({"scenario": scenario, "missing": True})
            scorecard_blocks.append(f"Scenario: {scenario}\n  EVALUATION ERROR")
            continue
        rows.append(summary)
        scorecard_blocks.append("\n".join(summary["scorecard_lines"]))

    # ── Table ────────────────────────────────────────────────────────────────

    col_w = 25
    table_lines: list[str] = []
    header = (
        f"{'Scenario':<{col_w}} "
        f"{'Critical':<10} {'Data':<6} {'Conversation':<14} {'Business':<10} {'Overall'}"
    )
    separator = "-" * 78
    table_lines.append(header)
    table_lines.append(separator)
    print(header)
    print(separator)

    passed_scenarios = 0
    total_scenarios = 0
    agg = {"critical": [0, 0], "data": [0, 0], "conversation": [0, 0], "business": [0, 0]}

    for row in rows:
        scenario = row["scenario"]
        if row.get("missing"):
            line = f"{scenario:<{col_w}} NO RESULT"
            print(line)
            table_lines.append(line)
            total_scenarios += 1
            continue

        cr = _fmt_score(row["critical"])
        da = _fmt_score(row["data"])
        co = _fmt_score(row["conversation"])
        bu = _fmt_score(row["business"])
        total_p = (row["critical"][0] + (row["data"][0] if row["data"] else 0) +
                   row["conversation"][0] + row["business"][0])
        total_t = (row["critical"][1] + (row["data"][1] if row["data"] else 0) +
                   row["conversation"][1] + row["business"][1])
        verdict = "PASS" if row["overall_pass"] else "FAIL"

        line = (
            f"{scenario:<{col_w}} "
            f"{cr:<10} {da:<6} {co:<14} {bu:<10} {total_p}/{total_t} {verdict}"
        )
        print(line)
        table_lines.append(line)

        total_scenarios += 1
        if row["overall_pass"]:
            passed_scenarios += 1

        agg["critical"][0] += row["critical"][0]
        agg["critical"][1] += row["critical"][1]
        if row["data"]:
            agg["data"][0] += row["data"][0]
            agg["data"][1] += row["data"][1]
        agg["conversation"][0] += row["conversation"][0]
        agg["conversation"][1] += row["conversation"][1]
        agg["business"][0] += row["business"][0]
        agg["business"][1] += row["business"][1]

    # ── Aggregate ────────────────────────────────────────────────────────────

    def pct(p: int, t: int) -> str:
        return f"{p * 100 // t}%" if t else "n/a"

    cp, ct = agg["critical"]
    dp, dt = agg["data"]
    vp, vt = agg["conversation"]
    bp, bt = agg["business"]

    agg_line1 = f"Scenarios: {passed_scenarios}/{total_scenarios} passed"
    agg_line2 = (
        f"Critical: {pct(cp, ct)}  "
        f"Data: {pct(dp, dt)}  "
        f"Conversation: {pct(vp, vt)}  "
        f"Business: {pct(bp, bt)}"
    )
    print()
    print(agg_line1)
    print(agg_line2)

    # ── Write consolidated scorecard ─────────────────────────────────────────

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    suite_path = RESULTS_DIR / f"suite_{timestamp}.txt"
    sections = "\n\n".join(scorecard_blocks)
    suite_path.write_text(
        sections
        + "\n\n"
        + separator + "\n"
        + "\n".join(table_lines)
        + "\n\n"
        + agg_line1 + "\n"
        + agg_line2 + "\n"
    )
    print(f"\nScorecard written to {suite_path}")

    sys.exit(0 if passed_scenarios == total_scenarios else 1)


if __name__ == "__main__":
    main()
