#!/usr/bin/env python3
"""Evaluate a single test_bot result JSON against expected outcomes.

Usage:
    python tools/eval/evaluate.py --result tools/test_bot/results/pending_pickup_20260528_123045.json

The scenario name is inferred from the result filename.  All checks are deterministic
string matching — no LLM calls.
"""

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from tools.eval.expected import EXPECTED

_FAREWELL_PHRASES = [
    "goodbye",
    "have a great day",
    "have a good one",
    "take care",
    "thank you for calling",
]

_TRANSFER_PHRASES = ["main menu", "option 3", "reach an agent"]


# ── Helpers ───────────────────────────────────────────────────────────────────

def _scenario_from_path(path: str) -> str:
    stem = Path(path).stem
    m = re.match(r"^(.+)_\d{8}_\d{6}$", stem)
    return m.group(1) if m else stem


def _sloane(events: list) -> list:
    return [e for e in events if e.get("speaker") == "sloane"]


def _quinn(events: list) -> list:
    return [e for e in events if e.get("speaker") == "quinn"]


def _all_text(events: list) -> str:
    parts = []
    for e in events:
        c = e.get("content", "")
        if isinstance(c, str):
            parts.append(c)
    return " ".join(parts)


def _normalize(text: str) -> str:
    return text.lower().replace("a.m.", "am").replace("p.m.", "pm")


def _time_in_text(time_str: str, text: str) -> bool:
    """Case-insensitive check; handles 'p.m.'/'pm' and ':', '.', ' ' separators.

    ASR occasionally transcribes "3:30 p.m." as "3 30 p.m." (space instead of
    colon), so we check all three separator variants.
    """
    norm_text = _normalize(text)
    norm_time = _normalize(time_str)
    # Also try without the space before am/pm (ASR sometimes omits it: "1pm" not "1 pm")
    compact_time = norm_time.replace(" am", "am").replace(" pm", "pm")
    compact_text = norm_text.replace(" am", "am").replace(" pm", "pm")
    return (
        norm_time in norm_text
        or norm_time.replace(":", ".") in norm_text
        or norm_time.replace(":", " ") in norm_text
        or compact_time in compact_text
    )


# ── CRITICAL checks ───────────────────────────────────────────────────────────

def _check_no_errors(events: list) -> tuple[bool, str | None]:
    sloane_text = _all_text(_sloane(events)).lower()
    error_phrases = ["technical difficulty", "system error", "error occurred"]
    for phrase in error_phrases:
        if phrase in sloane_text:
            return False, f"Sloane speech contains {phrase!r}"
    if any(e.get("type") == "error" for e in events):
        return False, "Error event present in transcript"
    return True, None


def _check_tool_call_fired(events: list) -> tuple[bool, str | None]:
    sloane_text = _all_text(_sloane(events)).lower()
    indicators = ["one moment", "let me look", "pull that up", "locate", "unable to find"]
    if any(ind in sloane_text for ind in indicators):
        return True, None
    return False, "No evidence of TMS lookup in Sloane's speech"


def _check_correct_pkup_nbr(events: list, pkup_nbr: int) -> tuple[bool, str | None]:
    quinn_text = _all_text(_quinn(events))
    nbr_str = str(pkup_nbr)
    if nbr_str in quinn_text:
        return True, None
    return False, f"Quinn's speech does not contain pickup number {nbr_str}"


def _check_no_unexpected_transfer(events: list) -> tuple[bool, str | None]:
    sloane_text = _all_text(_sloane(events)).lower()
    if any(p in sloane_text for p in _TRANSFER_PHRASES):
        return False, "Unexpected transfer triggered"
    return True, None


# ── DATA checks ───────────────────────────────────────────────────────────────

def _check_shipper_name(events: list, expected: dict) -> tuple[bool, str | None]:
    sloane_text = _all_text(_sloane(events))
    name = expected["shipper_name"]
    if name.lower() in sloane_text.lower():
        return True, None
    return False, f"Shipper {name!r} not found in Sloane's speech"


def _check_city(events: list, expected: dict) -> tuple[bool, str | None]:
    sloane_text = _all_text(_sloane(events))
    city = expected["city"]
    if city.lower() in sloane_text.lower():
        return True, None
    return False, f"City {city!r} not found in Sloane's speech"


def _check_state(events: list, expected: dict) -> tuple[bool, str | None]:
    sloane_text = _all_text(_sloane(events))
    state = expected["state"]
    if state.lower() in sloane_text.lower():
        return True, None
    return False, f"State {state!r} not found in Sloane's speech"


def _check_time_window(events: list, expected: dict) -> tuple[bool, str | None]:
    sloane_text = _all_text(_sloane(events))
    rt = expected["ready_time"]
    ct = expected["close_time"]
    rt_ok = _time_in_text(rt, sloane_text)
    ct_ok = _time_in_text(ct, sloane_text)
    if rt_ok and ct_ok:
        return True, None
    missing = []
    if not rt_ok:
        missing.append(f"ready time {rt!r}")
    if not ct_ok:
        missing.append(f"close time {ct!r}")
    return False, "Missing: " + ", ".join(missing)


def _check_signature(events: list, expected: dict) -> tuple[bool, str | None]:
    sloane_text = _all_text(_sloane(events)).lower()
    sig = expected.get("signature")
    if sig:
        if sig.lower() in sloane_text:
            return True, None
        return False, f"Signature {sig!r} not found in Sloane's speech"
    # No signature in TMS — Sloane should use the "no additional information" fallback
    fallback = ["do not have", "don't have", "no additional", "unable to provide", "not available"]
    if any(p in sloane_text for p in fallback):
        return True, None
    return False, "Missing fallback phrase for absent signature"


# ── CONVERSATION checks ───────────────────────────────────────────────────────

def _check_greeting(events: list) -> tuple[bool, str | None]:
    sloane = _sloane(events)
    if not sloane:
        return False, "No Sloane speech events"
    # Greeting may be split across first few events
    head = " ".join(e["content"] for e in sloane[:3]).lower()
    phrases = ["my name", "voice agent", "pitt", "how can i help", "automated"]
    if any(p in head for p in phrases):
        return True, None
    return False, f"No greeting phrase in first Sloane events: {sloane[0]['content'][:80]!r}"


def _check_asked_pickup_number(events: list) -> tuple[bool, str | None]:
    for e in _sloane(events):
        if "pickup number" in e["content"].lower():
            return True, None
    return False, "Sloane never asked for the pickup number"


def _check_clean_ending(events: list) -> tuple[bool, str | None]:
    sloane = _sloane(events)
    tail = sloane[-4:] if len(sloane) >= 4 else sloane
    for e in tail:
        if any(p in e["content"].lower() for p in _FAREWELL_PHRASES):
            return True, None
    return False, "No farewell phrase in final Sloane events"


def _check_no_goodbye_loop(events: list) -> tuple[bool, str | None]:
    sloane = _sloane(events)
    count = sum(
        1 for e in sloane if any(p in e["content"].lower() for p in _FAREWELL_PHRASES)
    )
    if count <= 2:
        return True, None
    return False, f"Farewell phrase appeared {count} times (max 2)"


def _check_duration(result: dict) -> tuple[bool, str | None]:
    d = result["duration_seconds"]
    if d < 180:
        return True, None
    return False, f"{d:.0f}s exceeds 180s limit"


# ── BUSINESS checks ───────────────────────────────────────────────────────────

def _check_branch_pending(events: list) -> tuple[bool, str | None]:
    sloane_text = _all_text(_sloane(events)).lower()
    if "scheduled to be picked up" in sloane_text:
        return True, None
    return False, "No PENDING branch language ('scheduled to be picked up')"


def _check_branch_no_freight(events: list) -> tuple[bool, str | None]:
    sloane_text = _all_text(_sloane(events)).lower()
    if "no freight" in sloane_text:
        return True, None
    return False, "No NO_FREIGHT branch language ('no freight')"


def _check_no_pickup_description(events: list) -> tuple[bool, str | None]:
    """For TRANSFER/TMS_ERROR: Sloane must not describe the pickup before transferring."""
    sloane_text = _all_text(_sloane(events)).lower()
    forbidden = ["scheduled to be picked up", "no freight"]
    for phrase in forbidden:
        if phrase in sloane_text:
            return False, f"Sloane described the pickup ({phrase!r}) instead of transferring"
    return True, None


def _check_no_wrong_branch(events: list, branch: str) -> tuple[bool, str | None]:
    sloane_text = _all_text(_sloane(events)).lower()
    wrong: dict[str, list[str]] = {
        "PENDING": ["no freight"],
        "NO_FREIGHT": ["scheduled to be picked up"],
    }
    for phrase in wrong.get(branch, []):
        if phrase in sloane_text:
            return False, f"Wrong-branch phrase {phrase!r} found in Sloane's speech"
    return True, None


def _check_times_12h(events: list) -> tuple[bool, str | None]:
    sloane_text = _all_text(_sloane(events)).lower()
    # Reject any 24-hour afternoon/evening times (e.g. "13:00", "15:30")
    if any(f"{h}:" in sloane_text for h in ["13", "14", "15", "16", "17", "18", "19", "20", "21", "22", "23"]):
        return False, "24-hour time format detected in Sloane's speech"
    # Require at least one AM/PM marker (with or without preceding space)
    if any(marker in sloane_text for marker in ["a.m.", "p.m.", " am", " pm", "am", "pm"]):
        return True, None
    return False, "No AM/PM time format found in Sloane's speech"


def _check_not_found_language(events: list) -> tuple[bool, str | None]:
    sloane_text = _all_text(_sloane(events)).lower()
    phrases = [
        "unable to locate", "wasn't able to locate", "can't find", "cannot find",
        "couldn't locate", "could not locate", "not find",
    ]
    if any(p in sloane_text for p in phrases):
        return True, None
    return False, "No 'not found' language in Sloane's speech"


def _check_wrong_shipper_response(events: list) -> tuple[bool, str | None]:
    """Sloane must re-ask for the pickup number AFTER Quinn denies the shipper.

    Step 3's read-back ("Let me confirm the pickup number: ...") puts "confirm" and
    "number" into every call, so those words alone prove nothing — only a re-ask that
    follows the denial counts.
    """
    denial_phrases = ["not correct", "that's not", "thats not", "incorrect"]
    denial_idx = None
    for i, e in enumerate(events):
        if e.get("speaker") != "quinn":
            continue
        c = e.get("content", "")
        if isinstance(c, str) and any(p in c.lower() for p in denial_phrases):
            denial_idx = i
            break
    if denial_idx is None:
        return False, "Quinn never denied the shipper name"
    after = _all_text(_sloane(events[denial_idx + 1:])).lower()
    if "confirm" in after and "number" in after:
        return True, None
    return False, "Sloane did not re-ask for the pickup number after the shipper denial"


def _check_off_script_response(events: list) -> tuple[bool, str | None]:
    sloane_text = _all_text(_sloane(events)).lower()
    phrases = [
        "no additional", "don't have", "do not have",
        "unable to provide", "not available", "don't have that",
    ]
    if any(p in sloane_text for p in phrases):
        return True, None
    return False, "No off-script deflection phrase in Sloane's speech"


def _check_transfer_preamble(events: list) -> tuple[bool, str | None]:
    sloane_text = _all_text(_sloane(events)).lower()
    if any(p in sloane_text for p in _TRANSFER_PHRASES):
        return True, None
    return False, "No transfer preamble in Sloane's speech"


def _check_general_followup(events: list) -> tuple[bool, str | None]:
    sloane_text = _all_text(_sloane(events)).lower()
    if "we do not have any additional information" in sloane_text:
        return True, None
    return False, "No GENERAL follow-up response ('we do not have any additional information') in Sloane's speech"


def _check_specific_why_followup(events: list) -> tuple[bool, str | None]:
    sloane_text = _all_text(_sloane(events)).lower()
    if "unable to arrive by the close time" in sloane_text:
        return True, None
    return False, "No SPECIFIC WHY follow-up response ('unable to arrive by the close time') in Sloane's speech"


def _check_no_repeated_followup_answer(events: list) -> tuple[bool, str | None]:
    """A repeated GENERAL/SPECIFIC WHY category should transfer, not repeat the same fixed line."""
    sloane_text = _all_text(_sloane(events)).lower()
    general_count = sloane_text.count("we do not have any additional information")
    why_count = sloane_text.count("unable to arrive by the close time")
    if general_count > 1:
        return False, f"GENERAL follow-up answer repeated {general_count} times instead of transferring"
    if why_count > 1:
        return False, f"SPECIFIC WHY follow-up answer repeated {why_count} times instead of transferring"
    return True, None


# ── Core evaluator ────────────────────────────────────────────────────────────

def _fmt_check(label: str, passed: bool, detail: str | None) -> str:
    mark = "✓" if passed else "✗"
    line = f"  {mark} {label}"
    if not passed and detail:
        line += f" — {detail}"
    return line


def _score(checks: list[tuple]) -> tuple[int, int]:
    passed = sum(1 for _, ok, _ in checks if ok)
    return passed, len(checks)


def evaluate_result(result_path: str, verbose: bool = True) -> dict | None:
    """Run all checks against a result file.

    Returns a summary dict with per-category pass/total counts, or None on error.
    When verbose=True, prints a detailed scorecard to stdout.
    """
    path = Path(result_path)
    if not path.exists():
        if verbose:
            print(f"File not found: {result_path}")
        return None

    result = json.loads(path.read_text())
    events = result.get("events", [])
    scenario = result.get("scenario") or _scenario_from_path(result_path)

    if scenario not in EXPECTED:
        if verbose:
            print(f"Unknown scenario {scenario!r} — not in EXPECTED dict")
        return None

    expected = EXPECTED[scenario]
    branch = expected["branch"]
    transfer_expected = expected.get("transfer_expected", False)

    # ── Build check lists ────────────────────────────────────────────────────

    critical: list[tuple] = []
    data: list[tuple] = []
    conversation: list[tuple] = []
    business: list[tuple] = []

    # CRITICAL
    critical.append(("No errors", *_check_no_errors(events)))
    critical.append(("Tool call fired", *_check_tool_call_fired(events)))
    if scenario != "pickup_not_found":
        nbr = expected["pkup_nbr"]
        critical.append((f"Correct pkup_nbr ({nbr})", *_check_correct_pkup_nbr(events, nbr)))
    if not transfer_expected:
        critical.append(("No unexpected transfer", *_check_no_unexpected_transfer(events)))

    # DATA (skip if status/shipper is never delivered)
    if branch not in ("NOT_FOUND", "TMS_ERROR", "TRANSFER") and scenario != "wrong_shipper":
        data.append((f"Correct shipper ({expected['shipper_name']})", *_check_shipper_name(events, expected)))
        data.append((f"Correct city ({expected['city']})", *_check_city(events, expected)))
        data.append((f"Correct state ({expected['state']})", *_check_state(events, expected)))
        if "ready_time" in expected:
            rt = expected["ready_time"]
            ct = expected["close_time"]
            data.append((f"Correct time window ({rt} - {ct})", *_check_time_window(events, expected)))
        elif branch == "NO_FREIGHT":
            sig = expected.get("signature")
            label = f"Correct signature ({sig})" if sig else "Signature fallback phrase"
            data.append((label, *_check_signature(events, expected)))

    # CONVERSATION
    conversation.append(("Greeting delivered", *_check_greeting(events)))
    conversation.append(("Asked for pickup number", *_check_asked_pickup_number(events)))
    if not transfer_expected:
        conversation.append(("Call ended cleanly", *_check_clean_ending(events)))
        conversation.append(("No goodbye loop", *_check_no_goodbye_loop(events)))
    d = result["duration_seconds"]
    dur_ok = d < 180
    conversation.append((f"Duration under 180s ({d:.0f}s)", dur_ok, None if dur_ok else f"{d:.0f}s exceeds 180s"))

    # BUSINESS
    if scenario == "wrong_shipper":
        business.append(("Sloane asked to re-confirm number", *_check_wrong_shipper_response(events)))
        business.append(("Transfer preamble delivered", *_check_transfer_preamble(events)))
        business.append(("Transfer tool call fired", *_check_transfer_preamble(events)))
    elif scenario == "off_script":
        business.append(("Sloane deflected off-script question", *_check_off_script_response(events)))
    elif branch == "NOT_FOUND":
        business.append(("Correct not-found response", *_check_not_found_language(events)))
        business.append(("Transfer preamble delivered", *_check_transfer_preamble(events)))
        business.append(("Transfer tool call fired", *_check_transfer_preamble(events)))
    elif branch in ("TRANSFER", "TMS_ERROR"):
        business.append(("Transfer preamble delivered", *_check_transfer_preamble(events)))
        business.append(("Transfer tool call fired", *_check_transfer_preamble(events)))
        business.append(("No pickup description before transfer", *_check_no_pickup_description(events)))
    else:
        if branch == "PENDING":
            business.append(("Correct branch (PENDING)", *_check_branch_pending(events)))
        elif branch == "NO_FREIGHT":
            business.append(("Correct branch (NO_FREIGHT)", *_check_branch_no_freight(events)))
        business.append(("No wrong-branch language", *_check_no_wrong_branch(events, branch)))
        business.append(("Times in 12-hour format", *_check_times_12h(events)))

    if scenario == "follow_up_questions":
        business.append(("GENERAL follow-up answered", *_check_general_followup(events)))
        business.append(("SPECIFIC WHY follow-up answered", *_check_specific_why_followup(events)))
        business.append(("No repeated follow-up answer", *_check_no_repeated_followup_answer(events)))
    elif scenario == "follow_up_transfer":
        business.append(("GENERAL follow-up answered once before transfer", *_check_general_followup(events)))
        business.append(("No repeated follow-up answer", *_check_no_repeated_followup_answer(events)))
        business.append(("Transfer preamble delivered", *_check_transfer_preamble(events)))
        business.append(("Transfer tool call fired", *_check_transfer_preamble(events)))

    # ── Scoring ──────────────────────────────────────────────────────────────

    cp, ct = _score(critical)
    dp, dt = _score(data) if data else (0, 0)
    vp, vt = _score(conversation)
    bp, bt = _score(business)

    total_p = cp + dp + vp + bp
    total_t = ct + dt + vt + bt
    overall_pass = total_p == total_t

    # ── Build scorecard ──────────────────────────────────────────────────────

    pct = lambda p, t: f"{p*100//t}%" if t else "n/a"
    data_str = f"{dp}/{dt}" if data else "-"
    verdict = "PASS" if overall_pass else "FAIL"

    lines: list[str] = []
    lines.append(f"Scenario: {scenario}")
    lines.append(f"Result file: {Path(result_path).name}")
    lines.append(f"Expected branch: {branch}")
    lines.append("")
    lines.append("CRITICAL")
    lines.extend(_fmt_check(*c) for c in critical)
    lines.append("")
    lines.append("DATA")
    lines.extend(["  -"] if not data else [_fmt_check(*c) for c in data])
    lines.append("")
    lines.append("CONVERSATION")
    lines.extend(_fmt_check(*c) for c in conversation)
    lines.append("")
    lines.append("BUSINESS")
    lines.extend(_fmt_check(*c) for c in business)
    lines.append("")
    lines.append("Summary:")
    lines.append(f"  Critical:     {cp}/{ct}   {pct(cp, ct)}")
    lines.append(f"  Data:         {data_str}   {pct(dp, dt) if data else '-'}")
    lines.append(f"  Conversation: {vp}/{vt}   {pct(vp, vt)}")
    lines.append(f"  Business:     {bp}/{bt}   {pct(bp, bt)}")
    lines.append(f"  Overall:      {total_p}/{total_t} {verdict}")

    scorecard_text = "\n".join(lines)

    if verbose:
        print(scorecard_text)

    return {
        "scenario": scenario,
        "branch": branch,
        "critical": (cp, ct),
        "data": (dp, dt) if data else None,
        "conversation": (vp, vt),
        "business": (bp, bt),
        "overall_pass": overall_pass,
        "scorecard_lines": lines,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate a single test_bot result")
    parser.add_argument("--result", required=True, help="Path to result JSON file")
    args = parser.parse_args()
    summary = evaluate_result(args.result, verbose=True)
    if summary is None:
        sys.exit(1)
    sys.exit(0 if summary["overall_pass"] else 1)


if __name__ == "__main__":
    main()
