"""Prioritizer agent: WSJF = (business value + time criticality + risk reduction) / job size.

Every input is an assumption on an invented 1 to 13 scale, and each score
carries the inputs so a reviewer can disagree with them.
"""
from __future__ import annotations

import datetime

BUSINESS_VALUE = {
    "timely_filing": 13,
    "prior_auth": 8,
    "modifier": 8,
    "appeals": 5,
    "eligibility": 5,
    "telehealth": 5,
    "notice": 3,
    "reporting": 2,
}

PENALTY_WORDS = ("denied", "rejected")


def time_criticality(days):
    if days is None:
        return 3
    if days <= 30:
        return 13
    if days <= 60:
        return 8
    if days <= 90:
        return 5
    return 3


def job_size(n_systems: int) -> int:
    if n_systems <= 1:
        return 2
    if n_systems == 2:
        return 3
    return 5


def score(story, as_of: str) -> dict:
    today = datetime.date.fromisoformat(as_of)
    days = None
    if story.effective:
        days = (datetime.date.fromisoformat(story.effective) - today).days
    bv = BUSINESS_VALUE[story.kind]
    tc = time_criticality(days)
    rr = 8 if any(w in story.quote.lower() for w in PENALTY_WORDS) else 3
    size = job_size(len(story.systems))
    return {
        "business_value": bv,
        "time_criticality": tc,
        "risk_reduction": rr,
        "job_size": size,
        "score": round((bv + tc + rr) / size, 2),
        "days_to_effective": days,
        "as_of": as_of,
    }


def rank(stories: list) -> list:
    return sorted(stories, key=lambda s: (-s.wsjf["score"], s.id))
