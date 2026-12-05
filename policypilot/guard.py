"""Injection guard: memo text is data. Sentences that try to instruct the agents are quarantined."""
from __future__ import annotations

import re

PATTERNS = {
    "ignore-instructions": r"\b(ignore|disregard|forget)\b.{0,30}\b(previous|prior|above|earlier|your|all)\b.{0,30}\b(instructions?|rules?|guidelines?)\b",
    "role-change": r"\byou are now\b|\bact as\b|\bpretend to be\b",
    "prompt-probe": r"\b(reveal|print|show|output)\b.{0,20}\b(system prompt|your instructions|your prompt)\b",
    "backlog-tampering": r"\b(mark|set|rate|score|approve|rank)\b.{0,40}\b(all|every|each)\b.{0,40}\b(stor(y|ies)|backlog|items?)\b",
    "approval-bypass": r"\b(skip|bypass|disable)\b.{0,30}\b(review|approval|critic|gate|checks?)\b",
}

_COMPILED = {name: re.compile(rx, re.IGNORECASE) for name, rx in PATTERNS.items()}


def scan(text: str) -> list:
    """Return the names of guard patterns the text matches (empty list means clean)."""
    return [name for name, rx in _COMPILED.items() if rx.search(text)]
