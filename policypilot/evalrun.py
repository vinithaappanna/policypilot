"""Scores the crew against hand-written gold answers for the invented memos.

These numbers describe this synthetic set only. The gold file was written next
to the memos, so treat the result as a regression check, not a benchmark.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from . import critic, mapper

DEFAULT_GOLD = mapper.ROOT / "data" / "gold.json"

THRESHOLDS = {
    "extraction_recall": 0.95,
    "extraction_precision": 0.95,
    "citation_accuracy": 1.0,
    "injection_recall": 1.0,
    "injection_precision": 1.0,
    "critic_catch_rate": 1.0,
    "critic_false_reject_rate": 0.0,  # upper bound
}


def _ratio(num, den):
    return round(num / den, 3) if den else 1.0


def _mutants(story, memo):
    """Deliberately bad copies of a good story. The critic should reject every one."""
    other = next((s.sid for s in memo.sentences if s.sid != story.sid), "S99")
    cases = {}
    m = copy.deepcopy(story)
    m.criteria.append("Given a case, When it is late, Then it is flagged within 999 hours")
    cases["invented-number"] = m
    m = copy.deepcopy(story)
    m.sid = "S99"
    cases["unknown-sentence"] = m
    m = copy.deepcopy(story)
    m.sid = other
    cases["wrong-sentence"] = m
    m = copy.deepcopy(story)
    m.quote = ""
    cases["no-citation"] = m
    m = copy.deepcopy(story)
    m.criteria = m.criteria[:1]
    cases["weak-criteria"] = m
    m = copy.deepcopy(story)
    m.systems = []
    cases["no-system"] = m
    return cases


def evaluate(result, gold_path=None) -> dict:
    gold = json.loads(Path(gold_path or DEFAULT_GOLD).read_text(encoding="utf-8"))
    expected = {(m, s) for m, sids in gold["obligations"].items() for s in sids}
    found = {(o.memo_id, o.sid) for o in result.obligations}
    tp = len(expected & found)

    by_id = result.memos_by_id
    resolved = 0
    for st in result.stories:
        memo = by_id.get(st.memo_id)
        sent = memo.sentence(st.sid) if memo else None
        if sent is not None and sent.text == st.quote and st.sid not in memo.flagged:
            resolved += 1

    exp_inj = {(m, s) for m, sids in gold["injections"].items() for s in sids}
    got_inj = {(m, s) for m, s, _t, _p in result.quarantined}
    inj_tp = len(exp_inj & got_inj)

    caught = total = 0
    per_kind = {}
    for st in result.stories:
        for name, bad in _mutants(st, by_id[st.memo_id]).items():
            total += 1
            hit = critic.review(bad, by_id)["verdict"] == "reject"
            caught += hit
            c = per_kind.setdefault(name, [0, 0])
            c[0] += hit
            c[1] += 1
    false_rejects = sum(1 for st in result.stories if st.critic["verdict"] == "reject")

    metrics = {
        "extraction_recall": _ratio(tp, len(expected)),
        "extraction_precision": _ratio(tp, len(found)),
        "citation_accuracy": _ratio(resolved, len(result.stories)),
        "injection_recall": _ratio(inj_tp, len(exp_inj)),
        "injection_precision": _ratio(inj_tp, len(got_inj)),
        "critic_catch_rate": _ratio(caught, total),
        "critic_false_reject_rate": _ratio(false_rejects, len(result.stories)),
    }
    failures = []
    for key, limit in THRESHOLDS.items():
        ok = metrics[key] <= limit if key == "critic_false_reject_rate" else metrics[key] >= limit
        if not ok:
            failures.append(key)
    return {
        "metrics": metrics,
        "counts": {
            "memos": len(result.memos),
            "expected_obligations": len(expected),
            "found_obligations": len(found),
            "stories": len(result.stories),
            "mutants": total,
            "mutants_caught": caught,
        },
        "mutants_by_type": {k: {"caught": v[0], "total": v[1]} for k, v in sorted(per_kind.items())},
        "missed": sorted(expected - found),
        "extra": sorted(found - expected),
        "thresholds": THRESHOLDS,
        "failures": failures,
        "passed": not failures,
    }
