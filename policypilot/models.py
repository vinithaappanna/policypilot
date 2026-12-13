"""Plain data objects shared by every agent."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

KINDS = (
    "prior_auth",
    "timely_filing",
    "modifier",
    "appeals",
    "eligibility",
    "notice",
    "reporting",
    "telehealth",
)

KIND_LABELS = {
    "prior_auth": "Prior authorization",
    "timely_filing": "Timely filing",
    "modifier": "Modifier edit",
    "appeals": "Appeals",
    "eligibility": "Eligibility",
    "notice": "Member notices",
    "reporting": "Attestation and reporting",
    "telehealth": "Telehealth coding",
}


@dataclass(frozen=True)
class Sentence:
    memo_id: str
    sid: str
    text: str


@dataclass
class Memo:
    id: str
    title: str
    topic: str
    effective: Optional[str]
    sentences: list = field(default_factory=list)
    flagged: dict = field(default_factory=dict)  # sid -> guard pattern names

    def sentence(self, sid: str) -> Optional[Sentence]:
        for s in self.sentences:
            if s.sid == sid:
                return s
        return None


@dataclass
class Obligation:
    oid: str
    memo_id: str
    sid: str
    quote: str
    kind: str
    effective: Optional[str]


@dataclass
class Story:
    id: str
    oid: str
    memo_id: str
    sid: str
    quote: str
    kind: str
    title: str
    persona: str
    want: str
    benefit: str
    criteria: list
    systems: list
    rules: list
    effective: Optional[str]
    wsjf: Optional[dict] = None
    critic: Optional[dict] = None
    live_note: Optional[str] = None
    depends_on: list = field(default_factory=list)  # story ids that must finish first
    assignee: Optional[str] = None  # the reviewer asked to decide it
