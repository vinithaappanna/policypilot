"""Story writer agent: one user story per obligation, with Given/When/Then criteria.

The default writer is a deterministic template. An optional model may reword the
"want" line (see llm.py); the critic checks the result either way.
"""
from __future__ import annotations

import re

from .models import KIND_LABELS, Obligation, Story

PERSONAS = {
    "prior_auth": "billing specialist",
    "timely_filing": "revenue cycle manager",
    "modifier": "medical coder",
    "appeals": "appeals analyst",
    "eligibility": "front-desk scheduler",
    "notice": "patient communications lead",
    "reporting": "compliance officer",
    "telehealth": "medical coder",
}

BENEFITS = {
    "prior_auth": "imaging is not scheduled or billed without the authorization the payer now requires",
    "timely_filing": "claims are filed inside the new limit and are not denied for timing",
    "modifier": "claims are not denied by the new edit",
    "appeals": "appeals are filed inside the new window and acknowledged on time",
    "eligibility": "services are not delivered to members whose coverage was never checked",
    "notice": "letters meet the payer standard and members can understand them",
    "reporting": "attestations are filed on time and the roster stays current",
    "telehealth": "telehealth claims carry the code the payer now expects",
}

QUANTITY = re.compile(
    r"\b\d+(?:st|nd|rd|th)?\s+(?:business\s+days?|days?|hours?|grade)\b|\bcode\s+\d+\b|\bmodifier\s+\d+\b",
    re.IGNORECASE,
)


def quantities(text: str) -> list:
    seen = []
    for m in QUANTITY.finditer(text):
        q = " ".join(m.group(0).split())
        if q not in seen:
            seen.append(q)
    return seen


def _short(quote: str, words: int = 8) -> str:
    parts = quote.rstrip(".!?").split()
    text = " ".join(parts[:words])
    return text + ("..." if len(parts) > words else "")


def write_story(sid: str, ob: Obligation, systems: list, rules: list, system_names: dict) -> Story:
    label = KIND_LABELS[ob.kind]
    names = ", ".join(system_names.get(s, s) for s in systems) or "the product"
    when = f"on or after {ob.effective}" if ob.effective else "once the memo applies"
    criteria = [
        f"Given a case in scope of memo {ob.memo_id}, When it is processed {when}, "
        f'Then the product applies the payer rule: "{ob.quote}"',
    ]
    if ob.effective:
        criteria.append(
            f"Given a case dated before {ob.effective}, When it is processed, "
            "Then the previous rule still applies"
        )
    for q in quantities(ob.quote)[:2]:
        criteria.append(
            f"Given a case exactly at the threshold of {q}, When it is checked, "
            "Then the outcome follows the memo wording"
        )
    return Story(
        id=sid,
        oid=ob.oid,
        memo_id=ob.memo_id,
        sid=ob.sid,
        quote=ob.quote,
        kind=ob.kind,
        title=f"{label}: {_short(ob.quote)}",
        persona=PERSONAS[ob.kind],
        want=f"{names} to follow this payer rule: {_short(ob.quote, 14)}",
        benefit=BENEFITS[ob.kind],
        criteria=criteria,
        systems=list(systems),
        rules=list(rules),
        effective=ob.effective,
    )
