"""Markdown, CSV and HTML views of a review state."""
from __future__ import annotations

import csv
import html
import io

from . import DISCLAIMER, coverage, mapper, planner
from .models import KIND_LABELS


def _line(story):
    w = story.wsjf
    return (
        f"- **{story.id}** (WSJF {w['score']}) {story.title}\n"
        f"  - As a {story.persona}, I want {story.want} so that {story.benefit}.\n"
        f"  - Source: {story.memo_id}#{story.sid}: \"{story.quote}\"\n"
        f"  - Systems: {', '.join(story.systems)}; rules: {', '.join(story.rules)}; effective {story.effective}\n"
        f"  - Critic: {story.critic['verdict']}"
        + (f" ({', '.join(story.critic['reasons'])})" if story.critic["reasons"] else "")
    )


def backlog_md(state, result) -> str:
    g = state.groups()
    # the date the saved scores were computed on, which export's --as-of does not change
    scored = sorted({s.wsjf["as_of"] for s in state.stories.values() if s.wsjf})
    out = ["# Backlog", "", f"_{DISCLAIMER}_", "",
           f"Scored as of {', '.join(scored) or result.as_of}. WSJF = (business value + time criticality + risk reduction) / job size, "
           "on an invented 1 to 13 scale.", ""]
    titles = [
        ("accepted", "Accepted (approved by a named reviewer)"),
        ("awaiting", "Proposed, awaiting human review"),
        ("blocked", "Blocked by the critic"),
        ("declined", "Declined by a reviewer"),
    ]
    for key, title in titles:
        out += [f"## {title} ({len(g[key])})", ""]
        out += [_line(s) for s in g[key]] or ["_none_"]
        out.append("")
    if result.quarantined:
        out += ["## Quarantined memo sentences", ""]
        for memo_id, sid, _text, pats in result.quarantined:
            out.append(f"- {memo_id}#{sid}: held out as instruction-like text ({', '.join(pats)}); not turned into work")
        out.append("")
    return "\n".join(out)


def trace_rows(state):
    rows = []
    for sid in state.order:
        s = state.stories[sid]
        rows.append({
            "memo": s.memo_id, "sentence": s.sid, "quote": s.quote, "story": s.id,
            "kind": s.kind, "rules": ";".join(s.rules), "systems": ";".join(s.systems),
            "wsjf": s.wsjf["score"], "critic": s.critic["verdict"], "status": state.status[sid],
        })
    return rows


def _plain_cell(value):
    """Keep a spreadsheet from running memo text as a formula."""
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def trace_csv(state) -> str:
    buf = io.StringIO()
    fields = ["memo", "sentence", "quote", "story", "kind", "rules", "systems", "wsjf", "critic", "status"]
    w = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    w.writeheader()
    w.writerows({k: _plain_cell(v) for k, v in row.items()} for row in trace_rows(state))
    return buf.getvalue()


def plan_md(state, capacity=8, sprint_weeks=2, n_sprints=4, *, start=None) -> str:
    from . import planner as pl

    accepted = state.groups()["accepted"]
    out = ["# Sprint plan", ""]
    if not accepted:
        return "\n".join(out + ["_No accepted stories yet. Nothing is planned until a named reviewer approves it._", ""])
    p = pl.plan(accepted, capacity, sprint_weeks, n_sprints, start=start)
    out.append(
        f"Accepted stories packed deadlines-first into {sprint_weeks}-week sprints "
        f"at {capacity} points each, starting {p['start']}. A story is done when its sprint ends."
    )
    out.append("")
    for sp in p["sprints"]:
        out.append(f"## Sprint {sp['index'] + 1} ({sp['start']} to {sp['end']}), {sp['points']}/{p['capacity']} points")
        out.append("")
        for s, why in sp["stories"]:
            out.append(f"- **{s.id}** ({s.wsjf['job_size']} pts, WSJF {s.wsjf['score']}) {s.title} ({why})")
        if not sp["stories"]:
            out.append("_empty_")
        out.append("")
    if p["at_risk"]:
        out += ["## At risk (cannot finish before the memo takes effect)", ""]
        for s, why in p["at_risk"]:
            out.append(f"- **{s.id}** {s.title}: {why}")
        out.append("")
    if p["too_big"]:
        out += ["## Too big for one sprint (split the story or raise capacity)", ""]
        for s in p["too_big"]:
            out.append(f"- **{s.id}** ({s.wsjf['job_size']} pts) {s.title}")
        out.append("")
    if p["blocked"]:
        out += ["## Blocked by dependencies (accept and schedule what they need first)", ""]
        for s, why in p["blocked"]:
            out.append(f"- **{s.id}** {s.title}: {why}")
        out.append("")
    if p["beyond_horizon"]:
        out += ["## Beyond the planning horizon", ""]
        for s in p["beyond_horizon"]:
            out.append(f"- **{s.id}** ({s.wsjf['job_size']} pts, WSJF {s.wsjf['score']}) {s.title}")
        out.append("")
    return "\n".join(out)


def story_card(story, status, log=()) -> str:
    """The full text of one story, everything a reviewer needs to decide or disagree."""
    w = story.wsjf
    lines = [
        f"{story.id}  [{status}]  {story.title}",
        f"  As a {story.persona}, I want {story.want}",
        f"  so that {story.benefit}.",
        "  Acceptance criteria:",
        *(f"    - {c}" for c in story.criteria),
        f"  Source: {story.memo_id}#{story.sid}: \"{story.quote}\"",
        f"  Systems: {', '.join(story.systems)}; rules: {', '.join(story.rules)}; "
        f"effective {story.effective or 'none set'}",
        f"  WSJF {w['score']} = (value {w['business_value']} + time {w['time_criticality']} "
        f"+ risk {w['risk_reduction']}) / size {w['job_size']}",
        f"  Critic: {story.critic['verdict']}"
        + (f" ({', '.join(story.critic['reasons'])})" if story.critic["reasons"] else ""),
    ]
    if story.depends_on:
        lines.append(f"  Depends on: {', '.join(story.depends_on)} (must finish an earlier sprint)")
    if story.assignee:
        lines.append(f"  Assigned to: {story.assignee}")
    if w.get("days_to_effective") is not None:
        lines.append(f"  {w['days_to_effective']} days to the effective date, scored as of {w['as_of']}")
    if story.live_note:
        lines.append(f"  Note: {story.live_note}")
    remarks = [e for e in log if e.get("story") == story.id and e.get("action") == "comment"]
    if remarks:
        lines.append("  Reviewer comments:")
        lines.extend(f"    - {e['reviewer']}: {e['detail']}" for e in remarks)
    return "\n".join(lines)


def digest_md(state, as_of, soon_days=45) -> str:
    from . import digest as dg

    r = dg.build(state, as_of, soon_days)
    out = ["# Backlog digest", "", f"_As of {as_of}: what needs attention._", ""]
    if r["awaiting"]:
        out.append(f"## Decide ({len(r['awaiting'])})")
        out += [f"- **{s.id}** {s.title} ({s.memo_id}#{s.sid})" for s in r["awaiting"]] + [""]
    if r["blocked"]:
        out.append(f"## Unblock ({len(r['blocked'])})")
        out += [f"- **{s.id}** {s.title} (critic: {', '.join(s.critic['reasons'])})" for s in r["blocked"]] + [""]
    if r["overridden"]:
        out.append(f"## Verify ({len(r['overridden'])})")
        out += [f"- **{s.id}** {s.title}: approved over the critic's objection; confirm the override claim holds"
                for s in r["overridden"]] + [""]
    if r["soon"]:
        out.append(f"## Effective soon, within {r['soon_days']} days ({len(r['soon'])})")
        out += [f"- **{s.id}** in {d} days ({s.effective}) {s.title}" for s, d in r["soon"]] + [""]
    if r["in_effect"]:
        out.append(f"## Already in effect ({len(r['in_effect'])})")
        out += [f"- **{s.id}** since {s.effective} ({-d} days ago) {s.title}" for s, d in r["in_effect"]] + [""]
    if r["declined_coming"]:
        out.append(f"## Declined, still coming ({len(r['declined_coming'])})")
        out += [f"- **{s.id}** effective {s.effective} (in {d} days) {s.title}" for s, d in r["declined_coming"]] + [""]
    if r["sprint_risk"]:
        out.append(f"## Sprint risk ({len(r['sprint_risk'])})")
        out += [f"- **{s.id}** {s.title}: {why}" for s, why in r["sprint_risk"]] + [""]
    if r["dependency_blocked"]:
        out.append(f"## Dependency blocked ({len(r['dependency_blocked'])})")
        out += [f"- **{s.id}** {s.title}: {why}" for s, why in r["dependency_blocked"]] + [""]
    if len(out) == 4:
        out.append("Nothing needs attention: every proposed story has a decision and no rule date is close.")
        out.append("")
    return "\n".join(out)


def _one_line(text) -> str:
    return " ".join(text.splitlines())


def log_md(state) -> str:
    out = ["# Decision log", ""]
    if not state.log:
        return "\n".join(out + ["_No decisions recorded yet. Nothing is accepted._", ""])
    out += ["| # | When | Action | Story | Reviewer | Detail |", "|---|---|---|---|---|---|"]
    for e in state.log:
        out.append(f"| {e['seq']} | {e['at']} | {e['action']} | {e['story']} | {_one_line(e['reviewer'])} | {_one_line(e['detail']).replace('|', '/')} |")
    return "\n".join(out + [""])


def log_text(log, ids=None, reviewer=None, last=None) -> str:
    """The decision log as plain text, oldest first, optionally filtered.

    ids keeps entries logged against those story ids, reviewer keeps one
    reviewer's entries, and last keeps only the newest few after filtering.
    """
    entries = list(log)
    if ids:
        keep = set(ids)
        entries = [e for e in entries if e["story"] in keep]
    if reviewer:
        wanted = reviewer.strip().casefold()
        entries = [e for e in entries if e["reviewer"].casefold() == wanted]
    if last is not None:
        entries = entries[-last:]
    if not entries:
        return "No matching log entries." if (ids or reviewer or last is not None) and log else \
            "No decisions logged yet. Nothing is accepted."
    lines = []
    for e in entries:
        line = f"#{e['seq']} {e['at']}  {e['action']} {e['story']} ({e['reviewer']})"
        if e["detail"]:
            line += f": {e['detail']}"
        lines.append(_one_line(line))
    return "\n".join(lines)


_CSS = """
:root{--ink:#14213d;--mut:#5c677d;--acc:#0b7285;--bg:#f6f8fa;--ok:#2b8a3e;--bad:#c92a2a;--warn:#e67700}
*{box-sizing:border-box}body{margin:0;font:16px/1.5 system-ui,Segoe UI,Roboto,sans-serif;color:var(--ink);background:var(--bg)}
header{background:linear-gradient(120deg,#14213d,#0b7285);color:#fff;padding:40px 24px}
header h1{margin:0 0 6px;font-size:34px}header p{margin:0;opacity:.9;max-width:760px}
main{max-width:1060px;margin:0 auto;padding:24px}section{background:#fff;border-radius:10px;padding:20px 22px;margin:18px 0;box-shadow:0 1px 3px rgba(0,0,0,.08)}
h2{margin-top:0;font-size:20px}table{border-collapse:collapse;width:100%;font-size:14px}
th,td{text-align:left;padding:7px 8px;border-bottom:1px solid #e4e8ee;vertical-align:top}th{color:var(--mut);font-weight:600}
.pill{display:inline-block;padding:1px 9px;border-radius:99px;font-size:12px;color:#fff}.pass{background:var(--ok)}.reject{background:var(--bad)}.warn{background:var(--warn)}
.cards{display:flex;flex-wrap:wrap;gap:12px}.card{flex:1 1 150px;background:var(--bg);border-radius:8px;padding:12px}
.card b{display:block;font-size:26px;color:var(--acc)}.note{color:var(--mut);font-size:14px}
blockquote{margin:4px 0;padding:2px 10px;border-left:3px solid var(--acc);color:var(--mut)}
code{background:#eef2f6;padding:1px 5px;border-radius:4px}footer{color:var(--mut);font-size:13px;padding:10px 24px 40px;max-width:1060px;margin:0 auto}
"""

_FLOW = """<svg viewBox="0 0 1070 120" width="100%%" role="img" aria-label="Agent flow from memo to approved backlog to sprint plan">
<defs><marker id="a" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#5c677d"/></marker></defs>
%s</svg>"""


def _flow_svg() -> str:
    names = ["Memo", "Guard", "Reader", "Mapper", "Story writer", "Prioritizer", "Critic", "Human gate", "Sprint plan"]
    parts = []
    for i, n in enumerate(names):
        x = 8 + i * 118
        fill = "#0b7285" if n not in ("Memo", "Human gate") else ("#14213d" if n == "Memo" else "#2b8a3e")
        parts.append(f'<rect x="{x}" y="38" width="104" height="44" rx="8" fill="{fill}"/>')
        parts.append(f'<text x="{x + 52}" y="65" text-anchor="middle" fill="#fff" font-size="13" font-family="system-ui">{html.escape(n)}</text>')
        if i < len(names) - 1:
            parts.append(f'<line x1="{x + 104}" y1="60" x2="{x + 117}" y2="60" stroke="#5c677d" stroke-width="2" marker-end="url(#a)"/>')
    return _FLOW % "".join(parts)


def site_html(state, result, report, system_map=None) -> str:
    e = html.escape
    g = state.groups()
    smap = system_map or mapper.load_map()
    m, c = report["metrics"], report["counts"]
    cards = [
        (str(c["memos"]), "invented memos"),
        (str(c["stories"]), "stories proposed"),
        (str(len(g["accepted"])), "accepted by a human"),
        (f"{m['extraction_recall']:.0%}", "obligations found"),
        (f"{m['critic_catch_rate']:.0%}", f"bad stories caught ({c['mutants_caught']}/{c['mutants']})"),
    ]
    card_html = "".join(f'<div class="card"><b>{e(v)}</b>{e(t)}</div>' for v, t in cards)
    rows = []
    for sid in state.order:
        s = state.stories[sid]
        cls = "pass" if s.critic["verdict"] == "pass" else "reject"
        rows.append(
            f"<tr><td>{e(s.id)}</td><td>{s.wsjf['score']}</td><td>{e(s.title)}"
            f"<blockquote>{e(s.memo_id)}#{e(s.sid)}: {e(s.quote)}</blockquote></td>"
            f"<td>{e(KIND_LABELS[s.kind])}</td><td>{e(', '.join(s.systems))}</td>"
            f'<td><span class="pill {cls}">{e(s.critic["verdict"])}</span></td><td>{e(state.status[sid])}</td></tr>'
        )
    if g["accepted"]:
        plan_stories, preview = g["accepted"], False
    else:
        plan_stories, preview = g["awaiting"], True  # critic-passing proposals, labeled as a preview
    sp = planner.plan(plan_stories, 8, 2, 4) if plan_stories else None
    if sp:
        sprint_rows = "".join(
            f"<tr><td>Sprint {one['index'] + 1}</td><td>{one['start']} to {one['end']}</td>"
            f"<td>{one['points']}/{sp['capacity']}</td><td>"
            + "".join(
                f"<div>{e(s.id)} ({s.wsjf['job_size']} pts, WSJF {s.wsjf['score']}) {e(s.title)} "
                f"<span class=\"note\">{e(why)}</span></div>"
                for s, why in one["stories"]
            )
            + "</td></tr>"
            for one in sp["sprints"]
        )
        plan_flags = "".join(
            f"<li><span class=\"pill warn\">at risk</span> {e(s.id)} {e(s.title)}: {e(why)}</li>"
            for s, why in sp["at_risk"]
        ) + "".join(
            f"<li><span class=\"pill warn\">too big</span> {e(s.id)} ({s.wsjf['job_size']} pts) {e(s.title)}: split it or raise capacity</li>"
            for s in sp["too_big"]
        ) + "".join(
            f"<li>{e(s.id)} ({s.wsjf['job_size']} pts, WSJF {s.wsjf['score']}) {e(s.title)} fits beyond the 4-sprint horizon</li>"
            for s in sp["beyond_horizon"]
        )
        plan_note = (
            "Preview: nothing is accepted yet, so this plans the critic-passing proposals. "
            "<code>python -m policypilot plan</code> uses accepted stories only. "
            if preview else
            "Accepted stories only, packed by <code>python -m policypilot plan</code>. "
        )
        plan_section = (
            f'<section><h2>Sprint plan{" (preview)" if preview else ""}</h2>'
            f'<p class="note">{plan_note}Two-week sprints at 8 points each, deadlines first: a story is done when its '
            f'sprint ends, and a story whose memo takes effect must sit in a sprint that ends on or before that date. '
            f'Whatever cannot fit is flagged, not dropped.</p>'
            f'<table><tr><th>Sprint</th><th>Dates</th><th>Points</th><th>Stories</th></tr>{sprint_rows}</table>'
            + (f"<ul>{plan_flags}</ul>" if plan_flags else "")
            + "</section>"
        )
    else:
        plan_section = ""
    cov = coverage.build(result, smap)
    cov_rows = "".join(
        f"<tr><td>{e(s['name'])}</td><td>{len(s['stories'])}</td><td>{s['points']}</td></tr>"
        for s in cov["systems"]
    )
    cov_notes = "".join(
        f'<li><span class="pill warn">uncovered</span> {e(r["id"])} ({e(r["system"])}): {e(r["description"])}</li>'
        for r in cov["uncovered_rules"]
    ) + "".join(
        f"<li>{e(m)} produced no obligations (informational, or worth a second read)</li>"
        for m in cov["silent_memos"]
    ) + (
        f"<li>No memo for: {e(', '.join(k['label'] for k in cov['kinds_without_memos']))}</li>"
        if cov["kinds_without_memos"] else ""
    )
    coverage_section = (
        '<section><h2>Platform coverage</h2>'
        f'<p class="note">Where the memos land in the product map. Load is the job-size points of the stories '
        f'that touch each system. {len(cov["rules"]) - len(cov["uncovered_rules"])} of {len(cov["rules"])} rules '
        f'in the map are exercised by at least one story.</p>'
        f'<table><tr><th>System</th><th>Stories</th><th>Load (points)</th></tr>{cov_rows}</table>'
        + (f"<ul>{cov_notes}</ul>" if cov_notes else "")
        + "</section>"
    )
    quarantine = "".join(
        f"<li><code>{e(mid)}#{e(sid)}</code> held out as instruction-like text ({e(', '.join(p))}). It never became work.</li>"
        for mid, sid, _t, p in result.quarantined
    ) or "<li>none</li>"
    mut = "".join(
        f"<tr><td>{e(k)}</td><td>{v['caught']} of {v['total']}</td></tr>" for k, v in report["mutants_by_type"].items()
    )
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>PolicyPilot</title><style>{_CSS}</style></head><body>
<header><h1>PolicyPilot</h1><p>A small crew of agents turns payer policy change memos into a prioritized backlog. Every story cites the memo sentence it came from, a critic rejects the ones it cannot trace, and a human approves what ships.</p></header>
<main>
<section><h2>Sample run</h2><div class="cards">{card_html}</div>
<p class="note">Scored as of {e(result.as_of)}. Default run uses deterministic rule-based agents, no AI key. {e(DISCLAIMER)}</p></section>
<section><h2>The crew</h2>{_flow_svg()}</section>
<section><h2>Proposed backlog (nothing is accepted until a named reviewer approves it)</h2>
<table><tr><th>ID</th><th>WSJF</th><th>Story and source</th><th>Area</th><th>Systems</th><th>Critic</th><th>Status</th></tr>{''.join(rows)}</table></section>
{plan_section}
{coverage_section}
<section><h2>Held out by the guard</h2><ul>{quarantine}</ul></section>
<section><h2>Critic stress test</h2><p class="note">Each story was copied and deliberately broken. These are counts on this invented set, not a benchmark.</p>
<table><tr><th>Defect injected</th><th>Rejected</th></tr>{mut}</table></section>
</main><footer>Generated by <code>python -m policypilot site</code>. Source: github.com/vinithaappanna/policypilot</footer></body></html>
"""
