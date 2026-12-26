"""Memo-diff: compare two versions of the same memo and say what the backlog must do.

Sentences are matched by wording. An obligation that survives with the same
words is unchanged. A close match is a change (numbers and dates are called
out). The rest are added or removed.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

from . import mapper, reader
from .memos import MemoError

_NUM = re.compile(r"\d+(?:st|nd|rd|th)?(?:\s+(?:business\s+)?(?:days?|hours?|grade))?", re.IGNORECASE)
SIMILAR = 0.6


@dataclass
class Change:
    kind: str  # added | removed | changed
    old: object = None  # Obligation or None
    new: object = None
    number_changes: list = field(default_factory=list)  # [(old, new)]
    systems: list = field(default_factory=list)
    action: str = ""


def _numbers(text: str) -> list:
    return [" ".join(m.group(0).split()) for m in _NUM.finditer(text)]


def _number_changes(old: str, new: str) -> list:
    a, b = _numbers(old), _numbers(new)
    if a == b:
        return []
    if len(a) == len(b):
        return [(x, y) for x, y in zip(a, b) if x != y]
    return [(", ".join(a) or "none", ", ".join(b) or "none")]


def diff_memos(old, new, system_map=None) -> dict:
    if old.id != new.id:
        raise MemoError(f"memo ids differ: {old.id} vs {new.id}; diff compares versions of one memo")
    smap = system_map or mapper.load_map()
    olds, news = reader.extract(old), reader.extract(new)
    unmatched_new = list(news)
    unmatched_old, same = [], []
    # identical wording first, so a similar sentence cannot claim an unchanged one
    for o in olds:
        exact = next((n for n in unmatched_new if n.quote == o.quote), None)
        if exact:
            unmatched_new.remove(exact)
            same.append(exact)
        else:
            unmatched_old.append(o)
    # then the closest pairs first, so memo order does not decide who gets a match
    scored = sorted(
        (-difflib.SequenceMatcher(None, o.quote.lower(), n.quote.lower()).ratio(), i, j)
        for i, o in enumerate(unmatched_old) for j, n in enumerate(unmatched_new)
    )
    pairs, taken = {}, set()
    for negative_ratio, i, j in scored:
        if -negative_ratio >= SIMILAR and i not in pairs and j not in taken:
            pairs[i] = unmatched_new[j]
            taken.add(j)
    changes = []
    for i, o in enumerate(unmatched_old):
        if i in pairs:
            changes.append(Change("changed", o, pairs[i], _number_changes(o.quote, pairs[i].quote)))
        else:
            changes.append(Change("removed", o, None))
    unmatched_new = [n for j, n in enumerate(unmatched_new) if j not in taken]
    for n in unmatched_new:
        changes.append(Change("added", None, n))
    for c in changes:
        ob = c.new or c.old
        c.systems, _ = mapper.map_impact(ob.kind, smap)
        if c.kind == "added":
            c.action = "write a new story"
        elif c.kind == "removed":
            c.action = "retire the story, keep it in the log"
        else:
            c.action = "update the story and its threshold criteria" if c.number_changes else "reword the story"
    effective = None
    if old.effective != new.effective:
        effective = (old.effective, new.effective)
    quarantined = sorted(set(new.flagged) | set(old.flagged))
    return {
        "memo": new.id,
        "title": new.title,
        "effective_change": effective,
        "unchanged": len(same),
        "changes": changes,
        "quarantined": quarantined,
        "reprioritize": bool(effective),
    }


def render_text(report: dict) -> str:
    out = [f"{report['memo']}: {report['title']}"]
    if report["effective_change"]:
        o, n = report["effective_change"]
        out.append(f"  EFFECTIVE DATE {o} -> {n}: re-score every story from this memo")
    out.append(f"  unchanged obligations: {report['unchanged']}")
    if not report["changes"] and not report["effective_change"]:
        out.append("  no obligation changes")
    for c in report["changes"]:
        ob = c.new or c.old
        out.append(f"  {c.kind.upper()} {ob.oid.split('#')[1]}: {ob.quote}")
        if c.kind == "changed":
            out.append(f"      was: {c.old.quote}")
        for a, b in c.number_changes:
            out.append(f"      number: {a} -> {b}")
        out.append(f"      systems: {', '.join(c.systems)}; action: {c.action}")
    if report["quarantined"]:
        out.append(f"  quarantined (instruction-like) sentences ignored: {', '.join(report['quarantined'])}")
    return "\n".join(out)
