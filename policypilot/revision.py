"""Revision intake: replace a memo with its new version, re-run the crew, and carry
human decisions forward.

Decisions are matched to stories by what they cite, not by the id a fresh run
would give them. A matched story keeps its old id, new obligations get ids never
used before, and retired ids stay retired, so each story's history stays with it.
A story keeps its approval only when its source sentence is unchanged and the
memo's effective date did not move. A reworded sentence or a moved date
re-proposes the story for a fresh decision. Reviewer edits and rescores stay on
an unchanged story, so an approval still refers to what was approved; a
re-proposed story gets fresh text and score. Reviewer assignments and dependency
links travel with the matched story; a link whose target retired is dropped and
logged. Obligations the revision removed retire with their history; new ones
arrive as fresh proposals. Carries, re-proposals and retirements all land in the
decision log.
"""
from __future__ import annotations

from pathlib import Path

from . import DEFAULT_AS_OF, critic, diff as memodiff, files, gate, mapper, pipeline
from .memos import MemoError, load_corpus, parse_memo

REVIEWER = "policypilot (memo refresh)"


def _corpus_file(memo_dir, memo_id) -> Path:
    for path in sorted(Path(memo_dir).glob("*.txt")):
        if parse_memo(path.read_text(encoding="utf-8"), source=path.name).id == memo_id:
            return path
    raise MemoError(f"no memo with id {memo_id} in {memo_dir}")


def _number(story_id) -> int:
    digits = story_id.rpartition("-")[2]
    return int(digits) if digits.isdigit() else 0


def _keep_ids(matches, old_state):
    """A story keeps its id across a refresh, and a retired id is never reused.

    The decision log and reviewer comments are filed by story id, so handing an
    id to a different obligation would attach one story's history to another.
    """
    seen = list(old_state.stories) + [e["story"] for e in old_state.log]
    last = max((_number(i) for i in seen), default=0)
    for story, old, _why in sorted(matches, key=lambda m: _number(m[0].id)):
        if old is None:
            last += 1
            story.id = f"S-{last:02d}"
        else:
            story.id = old.id


def _reviewer_changes(old, log) -> tuple:
    """(edited fields, rescored WSJF inputs) still in force on a story.

    Entries before a refresh that re-proposed it or dropped changes no longer apply.
    """
    fields, inputs = set(), set()
    for entry in log:
        if entry["story"] != old.id:
            continue
        action, detail = entry["action"], entry["detail"]
        if action == "refresh" and detail.startswith(("re-proposed", "dropped reviewer changes")):
            fields, inputs = set(), set()
        elif action == "edit":
            fields.add(detail.partition(":")[0])
        elif action == "rescore":
            inputs.update(change.split()[0] for change in detail.partition("; reason:")[0].split(", "))
    return ([f for f in gate.EDITABLE if f in fields],
            [k for k in gate.WSJF_INPUTS if k in inputs])


def _keep_text_and_score(story, old, fields, inputs, memos_by_id):
    """Put what the reviewer saw and decided on back onto an unchanged story."""
    for name in fields:
        setattr(story, name, getattr(old, name))
    if old.live_note and "want" not in fields:  # a live rewording is also what was reviewed
        story.want, story.live_note = old.want, old.live_note
    if inputs:
        w = story.wsjf
        w.update({k: old.wsjf[k] for k in inputs})
        w["score"] = round((w["business_value"] + w["time_criticality"] + w["risk_reduction"]) / w["job_size"], 2)
    story.critic = critic.review(story, memos_by_id)


def refresh(memo_dir, map_path, state_path, new_memo_path, as_of=None, clock=None) -> dict:
    text = Path(new_memo_path).read_text(encoding="utf-8")
    new_memo = parse_memo(text, source=str(new_memo_path))
    target = _corpus_file(memo_dir, new_memo.id)

    old_memos = load_corpus(memo_dir)
    old_state = gate.ReviewState.load(state_path, {m.id: m for m in old_memos}, clock or gate._now)
    old_memo = next(m for m in old_memos if m.id == new_memo.id)
    report_diff = memodiff.diff_memos(old_memo, new_memo, mapper.load_map(map_path))
    # obligations the diff matched as the same one reworded: new sentence id -> old wording
    changed_pairs = {c.new.sid: c.old.quote for c in report_diff["changes"] if c.kind == "changed"}

    original = target.read_bytes()
    files.write_bytes(target, text.encode("utf-8"))  # the corpus now holds the revision
    try:

        result = pipeline.run(memo_dir, map_path, as_of or DEFAULT_AS_OF)

        old_by_quote = {(s.memo_id, s.quote): s for s in old_state.stories.values()}
        used_old = set()
        matches = []  # (new story, old story or None, why it needs a fresh decision)
        for s in result.stories:
            old, why = None, None
            for o in old_state.stories.values():  # same obligation, same words
                if o.id not in used_old and o.memo_id == s.memo_id and o.quote == s.quote:
                    old, why = o, (None if o.effective == s.effective else "effective date moved")
                    break
            if old is None and s.memo_id == new_memo.id and s.sid in changed_pairs:
                o = old_by_quote.get((s.memo_id, changed_pairs[s.sid]))  # same obligation, reworded
                if o is not None and o.id not in used_old:
                    old, why = o, "quote changed"
            if old is not None:
                used_old.add(old.id)
            matches.append((s, old, why))
        _keep_ids(matches, old_state)

        kept_changes, dropped_changes = [], []
        for s, old, why in matches:
            if old is None:
                continue
            fields, inputs = _reviewer_changes(old, old_state.log)
            if why is None:
                _keep_text_and_score(s, old, fields, inputs, result.memos_by_id)
            if fields or inputs:
                (dropped_changes if why else kept_changes).append((s.id, fields + inputs))

        ranked = sorted(result.stories, key=lambda s: (-s.wsjf["score"], _number(s.id)))
        new_state = gate.ReviewState(ranked, result.memos_by_id, clock or gate._now)
        new_state.log = list(old_state.log)  # the decision history survives the rebuild

        carried, reproposed, added = [], [], []
        matched = []  # (new story, old story, why) for every carry or re-proposal
        for s in ranked:
            old, why = next((o, w) for n, o, w in matches if n is s)
            if old is None:
                added.append(s.id)
                continue
            matched.append((s, old, why))
            old_status = old_state.status[old.id]
            if why is None:
                if old_status != "proposed":
                    new_state.status[s.id] = old_status
                    carried.append((s.id, old.id, old_status))
                    new_state.note("refresh", s.id, REVIEWER,
                                   f"carried {old_status}; source sentence and effective date unchanged")
            else:
                reproposed.append((s.id, old.id, old_status, why))
                if old_status != "proposed":
                    new_state.note("refresh", s.id, REVIEWER,
                                   f"re-proposed after memo revision (was {old_status}; {why}); "
                                   "needs a fresh decision")
        retired = []
        for old in old_state.stories.values():
            if old.id in used_old:
                continue
            retired.append((old.id, f"{old.memo_id}#{old.sid}", old_state.status[old.id]))
            # logged even when undecided: the log is what keeps a retired id from being reused
            new_state.note("refresh", old.id, REVIEWER,
                           f"retired {old.id} ({old.memo_id}#{old.sid}, was {old_state.status[old.id]}): "
                           "source sentence removed by the revision")

        for sid, names in kept_changes:
            new_state.note("refresh", sid, REVIEWER, f"kept reviewer changes to {', '.join(names)}")
        for sid, names in dropped_changes:
            new_state.note("refresh", sid, REVIEWER,
                           f"dropped reviewer changes to {', '.join(names)}: they were made against the old source")

        # Reviewer metadata follows the story across the rebuild: the assignment is
        # still who should decide, and dependency links stay with the story. A
        # link whose target retired is dropped, and that is logged.
        kept = {s.id for s, _old, _why in matched}
        dropped_links = []
        for s, old, _why in matched:
            if old.assignee:
                s.assignee = old.assignee
            if old.depends_on:
                s.depends_on = [d for d in old.depends_on if d in kept]
                for d in old.depends_on:
                    if d not in kept:
                        dropped_links.append((s.id, d))
                        new_state.note("refresh", s.id, REVIEWER,
                                       f"dropped the dependency on {d}: that story was retired by the revision")

        new_state.save(state_path)
    except BaseException:
        # without the matching review state, the corpus goes back to the old memo
        files.write_bytes(target, original)
        raise
    return {
        "memo": new_memo.id, "title": new_memo.title, "file": target.name,
        "diff": report_diff, "carried": carried, "reproposed": reproposed,
        "retired": retired, "added": added, "quarantined": result.quarantined,
        "dropped_links": dropped_links,
        "kept_changes": kept_changes, "dropped_changes": dropped_changes,
        "stories": len(new_state.order),
    }


def render_text(report: dict) -> str:
    lines = [f"REFRESH {report['memo']}: {report['title']}",
             f"  corpus file rewritten: {report['file']}; backlog rebuilt, {report['stories']} stories", ""]
    lines.append(memodiff.render_text(report["diff"]))
    lines.append("")
    if report["carried"]:
        lines.append("Carried over (source sentence and effective date unchanged):")
        for new_id, old_id, status in report["carried"]:
            lines.append(f"  {new_id} stays {status}")
    if report["reproposed"]:
        lines.append("Re-proposed after the revision (needs a fresh decision):")
        for new_id, old_id, old_status, why in report["reproposed"]:
            lines.append(f"  {new_id} (was {old_status}): {why}")
    if report["retired"]:
        lines.append("Retired by the revision:")
        for old_id, cite, old_status in report["retired"]:
            lines.append(f"  {old_id} ({cite}, was {old_status})")
    if report["added"]:
        lines.append("New obligations turned into stories: " + ", ".join(report["added"]))
    if report.get("kept_changes"):
        lines.append("Reviewer edits and scores kept: " +
                     "; ".join(f"{sid} ({', '.join(names)})" for sid, names in report["kept_changes"]))
    if report.get("dropped_changes"):
        lines.append("Reviewer edits and scores NOT carried (source changed, redo if still wanted): " +
                     "; ".join(f"{sid} ({', '.join(names)})" for sid, names in report["dropped_changes"]))
    if report.get("dropped_links"):
        lines.append("Dependency links dropped because the target story retired: " +
                     ", ".join(f"{sid} no longer waits on {dep}" for sid, dep in report["dropped_links"]))
    if not (report["carried"] or report["reproposed"] or report["retired"] or report["added"]
            or report.get("dropped_links")):
        lines.append("No obligation changes; every decision stands.")
    return "\n".join(lines)
