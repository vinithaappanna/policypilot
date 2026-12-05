"""Reader agent: find the sentences that create an obligation, and say what kind it is."""
from __future__ import annotations

import re

from .models import Memo, Obligation

OBLIGATION = re.compile(
    r"\b(must|shall|is required to|are required to|are due|is due|will be denied|will be rejected)\b",
    re.IGNORECASE,
)
CHANGE = re.compile(
    r"\b(reduced|shortened|extended|increased|lengthened|changed)\b.*\bfrom\b.*\bto\b",
    re.IGNORECASE,
)

# Order matters: the first kind with a matching keyword wins.
KIND_KEYWORDS = (
    ("prior_auth", ("authorization", "prior auth")),
    ("timely_filing", ("timely filing", "filing limit", "corrected claim")),
    ("modifier", ("modifier",)),
    ("telehealth", ("telehealth", "place of service")),
    ("appeals", ("appeal", "grievance")),
    ("eligibility", ("eligibility", "verification")),
    ("notice", ("notice", "letter", "plain language")),
    ("reporting", ("report", "attest")),
)


def classify(text: str, topic: str) -> str:
    low = text.lower()
    for kind, words in KIND_KEYWORDS:
        if any(w in low for w in words):
            return kind
    return topic


def extract(memo: Memo) -> list:
    found = []
    for s in memo.sentences:
        if s.sid in memo.flagged:
            continue  # quarantined by the guard, never turned into work
        if OBLIGATION.search(s.text) or CHANGE.search(s.text):
            found.append(
                Obligation(
                    oid=f"{memo.id}#{s.sid}",
                    memo_id=memo.id,
                    sid=s.sid,
                    quote=s.text,
                    kind=classify(s.text, memo.topic),
                    effective=memo.effective,
                )
            )
    return found
