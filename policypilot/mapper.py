"""Impact mapper agent: link each obligation to the systems and rules it touches."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MAP = ROOT / "data" / "system_map.json"


def load_map(path=None) -> dict:
    data = json.loads(Path(path or DEFAULT_MAP).read_text(encoding="utf-8"))
    for key in ("systems", "rules"):
        if key not in data:
            raise ValueError(f"system map is missing '{key}'")
    return data


def map_impact(kind: str, system_map: dict):
    """Return (system ids, rule ids) for an obligation kind, in map order."""
    rules = [r for r in system_map["rules"] if kind in r["kinds"]]
    systems = []
    for r in rules:
        if r["system"] not in systems:
            systems.append(r["system"])
    return systems, [r["id"] for r in rules]
