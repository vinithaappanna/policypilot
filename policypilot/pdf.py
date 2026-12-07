"""PDF intake: pull the text out of a payer memo PDF so it can become a memo file.

Extraction uses pypdf when it is installed, and it only works on PDFs that
carry real text. A scanned image PDF has no text to extract and is refused
with a plain message instead of a garbled memo.
"""
from __future__ import annotations

from .memos import MemoError


def extract_text(path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        raise MemoError("reading PDFs needs pypdf: pip install pypdf") from None
    try:
        reader = PdfReader(str(path))
        pages = [(page.extract_text() or "") for page in reader.pages]
    except MemoError:
        raise
    except Exception as exc:  # pypdf raises several error types for a broken file
        raise MemoError(f"{path}: cannot read the PDF ({exc})") from None
    text = "\n\n".join(p for p in pages if p.strip())
    if not text.strip():
        raise MemoError(f"{path}: no text could be extracted; a scanned image PDF cannot be read")
    return text
