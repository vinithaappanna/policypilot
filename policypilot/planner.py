"""Sprint planner: pack accepted stories into capacity-limited sprints, deadlines first.

A story counts as done when its sprint ends. A story whose memo takes effect on
date E must sit in a sprint that ends on or before E. In each sprint the
planner first places stories whose last feasible sprint is the current one
(deadline-urgent, highest WSJF first), then fills the leftover capacity with
the highest-WSJF stories that fit. Whatever cannot be placed is reported with
the reason (at risk, too big, beyond the horizon), never silently dropped.
"""
from __future__ import annotations

import datetime


def _size(story) -> int:
    return story.wsjf["job_size"]


def _rank(stories) -> list:
    return sorted(stories, key=lambda s: (-s.wsjf["score"], s.id))


def plan(stories, capacity: int = 8, sprint_weeks: int = 2, n_sprints: int = 4, start: str = None) -> dict:
    if capacity < 1:
        raise ValueError("capacity must be at least 1 point")
    if sprint_weeks < 1:
        raise ValueError("sprint length must be at least 1 week")
    if n_sprints < 1:
        raise ValueError("at least 1 sprint is needed")
    stories = [s for s in stories if s.wsjf]
    if start is None:
        # deterministic default: the date the stories were scored against
        starts = sorted({s.wsjf["as_of"] for s in stories})
        start = starts[0] if starts else datetime.date.today().isoformat()
    day0 = datetime.date.fromisoformat(start)
    step = datetime.timedelta(weeks=sprint_weeks)

    def end(i: int) -> datetime.date:
        return day0 + step * (i + 1)

    def last_feasible(story):
        """Sprint index of the last sprint that ends on or before the effective date.

        None means no deadline (any sprint works); -1 means even the first
        sprint ends too late.
        """
        if not story.effective:
            return None
        e = datetime.date.fromisoformat(story.effective)
        if end(n_sprints - 1) <= e:
            return None  # deadline falls beyond the planning horizon; not binding here
        ok = [i for i in range(n_sprints) if end(i) <= e]
        return max(ok) if ok else -1

    ranked = _rank(stories)
    deadline = {s.id: last_feasible(s) for s in ranked}
    sprints = [
        {"index": i, "start": (day0 + step * i).isoformat(), "end": end(i).isoformat(),
         "points": 0, "stories": []}
        for i in range(n_sprints)
    ]
    at_risk, too_big = [], []
    remaining = []
    for s in ranked:
        if deadline[s.id] == -1:
            at_risk.append((s, f"no sprint ends on or before its effective date {s.effective}"))
        elif _size(s) > capacity:
            too_big.append(s)
        else:
            remaining.append(s)
    for i in range(n_sprints):
        room = capacity - sprints[i]["points"]
        urgent = [s for s in remaining if deadline[s.id] == i]
        for s in urgent:  # WSJF order already
            if _size(s) <= room:
                sprints[i]["stories"].append((s, f"deadline: effective {s.effective}"))
                sprints[i]["points"] += _size(s)
                room -= _size(s)
            else:
                at_risk.append((s, f"only sprints ending on or before {s.effective} qualify, and they were full"))
            remaining.remove(s)
        for s in list(remaining):  # fill what is left by WSJF
            if _size(s) <= room:
                sprints[i]["stories"].append((s, "wsjf rank"))
                sprints[i]["points"] += _size(s)
                room -= _size(s)
                remaining.remove(s)
    # What is left had no binding deadline inside the horizon. It is only safe
    # past the horizon when the next unplanned sprint would still end in time.
    beyond = []
    for s in remaining:
        if s.effective and end(n_sprints) > datetime.date.fromisoformat(s.effective):
            at_risk.append((s, f"the sprints ending on or before its effective date {s.effective} were full"))
        else:
            beyond.append(s)
    return {
        "capacity": capacity,
        "sprint_weeks": sprint_weeks,
        "start": day0.isoformat(),
        "sprints": sprints,
        "at_risk": at_risk,
        "too_big": too_big,
        "beyond_horizon": beyond,
    }


def render_text(p: dict, preview: bool = False) -> str:
    lines = []
    lines.append(
        "SPRINT PLAN (preview: includes stories still awaiting review)"
        if preview else "SPRINT PLAN (accepted stories only)"
    )
    lines.append(
        f"  capacity {p['capacity']} points per {p['sprint_weeks']}-week sprint, "
        f"starting {p['start']}; a story is done when its sprint ends"
    )
    for sp in p["sprints"]:
        lines.append(f"  Sprint {sp['index'] + 1}  {sp['start']} -> {sp['end']}  ({sp['points']}/{p['capacity']} points)")
        for s, why in sp["stories"]:
            lines.append(f"    {s.id} ({s.wsjf['job_size']} pts, WSJF {s.wsjf['score']}) {s.title}  [{why}]")
        if not sp["stories"]:
            lines.append("    (empty)")
    if p["at_risk"]:
        lines.append("  AT RISK (cannot finish before the memo takes effect)")
        for s, why in p["at_risk"]:
            lines.append(f"    {s.id} {s.title}: {why}")
    if p["too_big"]:
        lines.append("  TOO BIG FOR ONE SPRINT (split the story or raise capacity)")
        for s in p["too_big"]:
            lines.append(f"    {s.id} ({s.wsjf['job_size']} pts) {s.title}")
    if p["beyond_horizon"]:
        lines.append("  BEYOND THE PLANNING HORIZON (fit in a later sprint)")
        for s in p["beyond_horizon"]:
            lines.append(f"    {s.id} ({s.wsjf['job_size']} pts, WSJF {s.wsjf['score']}) {s.title}")
    return "\n".join(lines)
