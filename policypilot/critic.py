"""Critic agent: rejects any story it cannot trace back to the memo text."""
from __future__ import annotations

import re

_DIGITS = re.compile(r"\d+")


def _story_text(story) -> str:
    return " ".join([story.title, story.want, story.benefit, *story.criteria])


def review(story, memos_by_id: dict) -> dict:
    """Return {"verdict": "pass"|"reject", "reasons": [...]}."""
    reasons = []
    memo = memos_by_id.get(story.memo_id)
    sentence = memo.sentence(story.sid) if memo else None

    if not (story.memo_id and story.sid and story.quote):
        reasons.append("missing-citation")
    elif memo is None:
        reasons.append("unknown-memo")
    elif sentence is None:
        reasons.append("unknown-sentence")
    elif sentence.text != story.quote:
        reasons.append("quote-mismatch")
    if memo is not None and story.sid in memo.flagged:
        reasons.append("cites-quarantined-sentence")

    allowed = set(_DIGITS.findall(story.quote or ""))
    allowed.update(_DIGITS.findall(story.effective or ""))
    allowed.update(_DIGITS.findall(story.memo_id or ""))
    allowed.update(_DIGITS.findall(story.id or ""))
    if memo is not None:
        allowed.update(_DIGITS.findall(memo.effective or ""))
    invented = sorted(set(_DIGITS.findall(_story_text(story))) - allowed)
    if invented:
        reasons.append("invented-number:" + ",".join(invented))

    if len(story.criteria) < 2 or not all(
        c.startswith("Given ") and " When " in c and " Then " in c for c in story.criteria
    ):
        reasons.append("weak-criteria")
    if not story.systems:
        reasons.append("no-impacted-system")
    if memo is not None and story.effective != memo.effective:
        reasons.append("effective-date-mismatch")

    return {"verdict": "reject" if reasons else "pass", "reasons": reasons}
