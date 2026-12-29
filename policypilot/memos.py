"""Load memo files into sentences with stable ids (S1, S2, ...)."""
from __future__ import annotations

import datetime
import re
from pathlib import Path

from .guard import scan
from .models import KINDS, Memo, Sentence

_SPLIT = re.compile(r"(?<=[.!?])\s+")
# A period after one of these does not end a sentence. Only short, common ones:
# joining too much would merge two rules, or a rule and an injected line.
_NEVER_ENDS = re.compile(r"(?:^|[\s(])(?:e\.g|i\.e|vs|cf|Dr|Mr|Mrs|Ms)\.$")
_BEFORE_NUMBER = re.compile(r"(?:^|[\s(])(?:No|no|approx|Sec|sec)\.$")


class MemoError(ValueError):
    pass


def split_sentences(text: str) -> list:
    parts = []
    for piece in (p.strip() for p in _SPLIT.split(" ".join(text.split()))):
        if not piece:
            continue
        if parts and (_NEVER_ENDS.search(parts[-1])
                      or (piece[0].isdigit() and _BEFORE_NUMBER.search(parts[-1]))):
            parts[-1] = f"{parts[-1]} {piece}"
        else:
            parts.append(piece)
    return parts


def parse_memo(text: str, source: str = "<memo>") -> Memo:
    # Windows editors often start a UTF-8 file with a byte order mark
    head, sep, body = text.removeprefix("\ufeff").replace("\r\n", "\n").partition("\n---\n")
    if not sep:
        raise MemoError(f"{source}: missing '---' line between header and body")
    meta = {}
    for line in head.splitlines():
        if not line.strip():
            continue
        if ":" not in line:
            raise MemoError(f"{source}: bad header line {line!r}")
        key, value = line.split(":", 1)
        meta[key.strip().lower()] = value.strip()
    for required in ("id", "title", "topic"):
        if not meta.get(required):
            raise MemoError(f"{source}: missing header '{required}'")
    if meta["topic"] not in KINDS:
        raise MemoError(f"{source}: unknown topic {meta['topic']!r}; use one of {', '.join(KINDS)}")
    effective = meta.get("effective") or None
    if effective:
        try:
            datetime.date.fromisoformat(effective)
        except ValueError:
            raise MemoError(f"{source}: effective date {effective!r} is not YYYY-MM-DD") from None
    memo = Memo(id=meta["id"], title=meta["title"], topic=meta["topic"], effective=effective)
    parts = split_sentences(body)
    if not parts:
        raise MemoError(f"{source}: memo body is empty")
    for i, part in enumerate(parts, 1):
        sentence = Sentence(memo.id, f"S{i}", part)
        memo.sentences.append(sentence)
        hits = scan(part)
        if hits:
            memo.flagged[sentence.sid] = hits
    return memo


def load_corpus(directory) -> list:
    folder = Path(directory)
    files = sorted(folder.glob("*.txt"))
    if not files:
        raise MemoError(f"no .txt memos found in {folder}")
    memos, seen = [], set()
    for path in files:
        memo = parse_memo(path.read_text(encoding="utf-8"), source=path.name)
        if memo.id in seen:
            raise MemoError(f"duplicate memo id {memo.id}")
        seen.add(memo.id)
        memos.append(memo)
    return memos
