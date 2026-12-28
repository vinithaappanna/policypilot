"""Coverage: which parts of the product map the memos actually touch.

A rule is covered when at least one story from the current corpus triggers it.
A system's load is the job-size points of the stories that touch it. Uncovered
rules, quiet systems, obligation kinds with no memo, and memos that produced
no obligations are called out, not hidden. So is every sentence that did not
become a story, because the reader only recognizes certain wording and a person
is the check on what it passed over.
"""
from __future__ import annotations

import re

from .models import KINDS, KIND_LABELS

# Wording the reader does not treat as an obligation but a person probably would.
# A hint for where to look first, nothing more: it creates no story.
MIGHT_BE_A_RULE = re.compile(
    r"\b(may not|cannot|can not|will not|not (?:be )?(?:allowed|permitted|accepted|paid|covered)|"
    r"prohibited|no longer|requires?|required|need(?:s)? to|deadline|no later than)\b",
    re.IGNORECASE,
)


def unread(result) -> list:
    """Sentences that became no story and were not quarantined, likely rules first."""
    used = {(o.memo_id, o.sid) for o in result.obligations}
    rows = [{"memo": m.id, "sid": s.sid, "text": s.text, "check": bool(MIGHT_BE_A_RULE.search(s.text))}
            for m in result.memos for s in m.sentences
            if (m.id, s.sid) not in used and s.sid not in m.flagged]
    return sorted(rows, key=lambda r: not r["check"])  # stable: memo order within each group


def build(result, system_map: dict) -> dict:
    stories = result.stories
    by_rule = {r["id"]: [] for r in system_map["rules"]}
    by_system = {sid: [] for sid in system_map["systems"]}
    for s in stories:
        for rid in s.rules:
            by_rule.setdefault(rid, []).append(s)
        for sid in s.systems:
            by_system.setdefault(sid, []).append(s)
    rules = [{"id": r["id"], "system": r["system"], "description": r["description"],
              "stories": by_rule.get(r["id"], [])} for r in system_map["rules"]]
    systems = [{"id": sid, "name": system_map["systems"][sid], "stories": lst,
                "points": sum(x.wsjf["job_size"] for x in lst)}
               for sid, lst in by_system.items()]
    systems.sort(key=lambda s: (-s["points"], s["id"]))
    kinds = [{"kind": k, "label": KIND_LABELS[k],
              "memos": [m.id for m in result.memos if m.topic == k],
              "stories": [s.id for s in stories if s.kind == k]} for k in KINDS]
    silent = [m.id for m in result.memos if not any(o.memo_id == m.id for o in result.obligations)]
    return {
        "memos": len(result.memos),
        "rules": rules,
        "uncovered_rules": [r for r in rules if not r["stories"]],
        "systems": systems,
        "quiet_systems": [s for s in systems if not s["stories"]],
        "kinds": kinds,
        "kinds_without_memos": [k for k in kinds if not k["memos"]],
        "silent_memos": silent,
        "unread": unread(result),
    }


def render_text(c: dict) -> str:
    lines = [f"COVERAGE: what {c['memos']} memos touch in the product map"]
    covered = len(c["rules"]) - len(c["uncovered_rules"])
    lines.append(f"  RULES ({len(c['rules'])}): {covered} covered, {len(c['uncovered_rules'])} uncovered")
    for r in c["rules"]:
        if r["stories"]:
            ids = ", ".join(s.id for s in r["stories"])
            lines.append(f"    {r['id']} ({r['system']}): {len(r['stories'])} stories: {ids}")
        else:
            lines.append(f"    {r['id']} ({r['system']}): NO memo touches this rule: {r['description']}")
    lines.append("  SYSTEMS by load (job-size points of the stories that touch them)")
    for s in c["systems"]:
        if s["stories"]:
            lines.append(f"    {s['id']:<12} {len(s['stories'])} stories, {s['points']} points  ({s['name']})")
        else:
            lines.append(f"    {s['id']:<12} nothing touches it  ({s['name']})")
    missing = c["kinds_without_memos"]
    if missing:
        lines.append("  OBLIGATION KINDS WITH NO MEMO: " + ", ".join(k["label"] for k in missing))
    else:
        lines.append(f"  OBLIGATION KINDS: all {len(c['kinds'])} have at least one memo")
    if c["silent_memos"]:
        lines.append("  MEMOS WITH NO OBLIGATIONS (informational, or worth a second read): "
                     + ", ".join(c["silent_memos"]))
    if c["unread"]:
        lines.append(f"  SENTENCES WITH NO STORY ({len(c['unread'])}): the reader matches set wording, so skim these")
        for r in c["unread"]:
            mark = "CHECK " if r["check"] else ""
            lines.append(f"    {mark}{r['memo']}#{r['sid']}: {r['text']}")
    return "\n".join(lines)
