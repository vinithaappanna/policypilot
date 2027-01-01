"""Daily digest: what in the backlog needs a person's attention, and why.

Everything here is derived from the review state, the critic results, the
decision log and the sprint planner. The digest invents no new judgments; it
surfaces what the crew and the reviewer already said, ordered by urgency.
"""
from __future__ import annotations

import datetime

from . import planner


def _days(story, as_of: str):
    if not story.effective:
        return None
    return (datetime.date.fromisoformat(story.effective) - datetime.date.fromisoformat(as_of)).days


def build(state, as_of: str, soon_days: int = 45) -> dict:
    if soon_days < 0:
        raise ValueError("the soon window must be 0 days or more")
    g = state.groups()
    # An approved story the critic still rejects can only have got there by
    # override. Reading current state, not old log entries, drops withdrawn
    # approvals and ids that a memo refresh has since retired.
    overridden = sorted((s for s in g["accepted"] if s.critic["verdict"] == "reject"), key=lambda s: s.id)
    soon, in_effect, declined_coming = [], [], []
    for s in g["accepted"]:
        d = _days(s, as_of)
        if d is None:
            continue
        if d < 0:
            in_effect.append((s, d))
        elif d <= soon_days:
            soon.append((s, d))
        # accepted and comfortably ahead of the rule date needs no action
    for s in g["declined"]:
        d = _days(s, as_of)
        if d is not None and d >= 0:
            declined_coming.append((s, d))
    for bucket in (soon, in_effect, declined_coming):
        bucket.sort(key=lambda t: (t[1], t[0].id))
    sprint_plan = planner.plan(g["accepted"], start=as_of) if g["accepted"] else None
    owners = {}  # "Priya" and "priya" are one person; the first spelling by story id is shown
    for s in sorted(g["awaiting"] + g["blocked"], key=lambda s: s.id):
        if s.assignee:
            owners.setdefault(s.assignee.casefold(), (s.assignee, []))[1].append(s)
    assignments = [owners[key] for key in sorted(owners)]
    return {
        "as_of": as_of,
        "soon_days": soon_days,
        "awaiting": list(g["awaiting"]),
        "blocked": list(g["blocked"]),
        "assignments": assignments,
        "overridden": overridden,
        "soon": soon,
        "in_effect": in_effect,
        "declined_coming": declined_coming,
        "sprint_risk": sprint_plan["at_risk"] if sprint_plan else [],
        "dependency_blocked": sprint_plan["blocked"] if sprint_plan else [],
    }


def render_text(r: dict) -> str:
    lines = [f"DIGEST as of {r['as_of']}: what needs attention"]
    shown = False
    if r["awaiting"]:
        shown = True
        lines.append(f"  DECIDE ({len(r['awaiting'])}): proposed stories waiting on a named reviewer")
        for s in r["awaiting"]:
            lines.append(f"    {s.id} {s.title}  [{s.memo_id}#{s.sid}]")
    if r["blocked"]:
        shown = True
        lines.append(f"  UNBLOCK ({len(r['blocked'])}): rejected by the critic; approve only with "
                     "--override-critic REASON, or decline")
        for s in r["blocked"]:
            lines.append(f"    {s.id} {s.title} (critic: {', '.join(s.critic['reasons'])})")
    if r["assignments"]:
        shown = True
        total = sum(len(v) for _n, v in r["assignments"])
        lines.append(f"  ASSIGNED ({total}): proposed stories by owner")
        for name, stories in r["assignments"]:
            lines.append(f"    {name}: {', '.join(s.id for s in stories)}")
    if r["overridden"]:
        shown = True
        lines.append(f"  VERIFY ({len(r['overridden'])}): approved over the critic's objection; "
                     "confirm the override claim holds")
        for s in r["overridden"]:
            lines.append(f"    {s.id} {s.title} (critic said: {', '.join(s.critic['reasons'])})")
    if r["soon"]:
        shown = True
        lines.append(f"  EFFECTIVE SOON ({len(r['soon'])}): accepted stories whose rule takes effect "
                     f"within {r['soon_days']} days")
        for s, d in r["soon"]:
            lines.append(f"    {s.id} in {d} days ({s.effective}) {s.title}")
    if r["in_effect"]:
        shown = True
        lines.append(f"  ALREADY IN EFFECT ({len(r['in_effect'])}): accepted stories whose rule date passed")
        for s, d in r["in_effect"]:
            lines.append(f"    {s.id} since {s.effective} ({-d} days ago) {s.title}")
    if r["declined_coming"]:
        shown = True
        lines.append(f"  DECLINED, STILL COMING ({len(r['declined_coming'])}): declined stories whose "
                     "payer rule takes effect anyway")
        for s, d in r["declined_coming"]:
            lines.append(f"    {s.id} effective {s.effective} (in {d} days) {s.title}")
    if r["sprint_risk"]:
        shown = True
        lines.append(f"  SPRINT RISK ({len(r['sprint_risk'])}): accepted stories that cannot finish "
                     "before the memo takes effect")
        for s, why in r["sprint_risk"]:
            lines.append(f"    {s.id} {s.title}: {why}")
    if r["dependency_blocked"]:
        shown = True
        lines.append(f"  DEPENDENCY BLOCKED ({len(r['dependency_blocked'])}): accepted stories with unscheduled prerequisites")
        for s, why in r["dependency_blocked"]:
            lines.append(f"    {s.id} {s.title}: {why}")
    if not shown:
        lines.append("  Nothing needs attention: every proposed story has a decision and no rule "
                     "date is close.")
    return "\n".join(lines)
