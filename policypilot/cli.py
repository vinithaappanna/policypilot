"""Command line: run, show, approve, reject, edit, export, eval, site, demo, diff, plan, refresh, ingest, digest, coverage, rescore, reopen, withdraw, comment, depends, assign, log."""
from __future__ import annotations

import argparse
import contextlib
import json
import sys
from pathlib import Path

from . import DEFAULT_AS_OF, DISCLAIMER, coverage, digest, evalrun, files, gate, mapper, pdf, pipeline, planner, render, revision
from .llm import HTTPChatModel, ModelError
from .memos import MemoError, load_corpus, parse_memo
from .models import KINDS

COMMANDS = ("run", "show", "approve", "reject", "edit", "export", "eval", "site", "demo", "diff", "plan",
            "refresh", "ingest", "digest", "coverage", "rescore", "reopen", "comment", "depends", "assign",
            "log", "withdraw")


def _parser():
    p = argparse.ArgumentParser(prog="policypilot", description="Payer memo to backlog, with a human gate.")
    p.add_argument("--memos", default=str(mapper.ROOT / "memos"))
    p.add_argument("--map", default=None)
    p.add_argument("--out", default="out")
    p.add_argument("--as-of", default=DEFAULT_AS_OF,
                   help="date for scoring fresh runs and starting sprint plans (default: %(default)s)")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="start a new review state with unapproved proposals")
    r.add_argument("--live", action="store_true", help="let a live model reword the 'want' line")
    sh = sub.add_parser("show", help="print the backlog by status, or full cards for the given story ids")
    sh.add_argument("ids", nargs="*")
    a = sub.add_parser("approve", help="approve stories as a named reviewer")
    a.add_argument("ids", nargs="+")
    a.add_argument("--reviewer", required=True)
    a.add_argument("--override-critic", default=None, metavar="REASON")
    j = sub.add_parser("reject", help="decline a story")
    j.add_argument("id")
    j.add_argument("--reviewer", required=True)
    j.add_argument("--reason", required=True)
    e = sub.add_parser("edit", help="edit a story field (re-checked by the critic)")
    e.add_argument("id")
    e.add_argument("--reviewer", required=True)
    e.add_argument("--field", required=True)
    e.add_argument("--value", required=True)
    rc = sub.add_parser("rescore", help="adjust a story's WSJF inputs as a named reviewer (logged, re-ranked)")
    rc.add_argument("id")
    rc.add_argument("--reviewer", required=True)
    rc.add_argument("--set", dest="sets", action="append", required=True, metavar="INPUT=VALUE",
                    help="business-value, time-criticality, risk-reduction or job-size, 1-13; repeatable")
    rc.add_argument("--reason", required=True)
    ro = sub.add_parser("reopen", help="bring a declined story back to proposed (logged, reason required)")
    ro.add_argument("id")
    ro.add_argument("--reviewer", required=True)
    ro.add_argument("--reason", required=True)
    wd = sub.add_parser("withdraw", help="take back an approval (logged, reason required)")
    wd.add_argument("id")
    wd.add_argument("--reviewer", required=True)
    wd.add_argument("--reason", required=True)
    cm = sub.add_parser("comment", help="record a reviewer remark on a story (logged, shown on its card)")
    cm.add_argument("id")
    cm.add_argument("--reviewer", required=True)
    cm.add_argument("--text", required=True)
    dp = sub.add_parser("depends", help="link or drop story dependencies; the planner schedules dependencies first")
    dp.add_argument("id")
    dp.add_argument("--reviewer", required=True)
    dp.add_argument("--needs", nargs="+", metavar="ID", help="story ids this one depends on")
    dp.add_argument("--drop", nargs="+", metavar="ID", help="dependency ids to remove")
    asg = sub.add_parser("assign", help="route a proposed story to the reviewer who should decide it (logged)")
    asg.add_argument("id")
    asg.add_argument("--reviewer", required=True)
    dest = asg.add_mutually_exclusive_group(required=True)
    dest.add_argument("--to", help="who should review it")
    dest.add_argument("--clear", action="store_true", help="remove the assignment")
    sub.add_parser("export", help="write backlog.md, traceability.csv and decision_log.md")
    ev = sub.add_parser("eval", help="score against the gold answers; exit 1 if a gate fails")
    ev.add_argument("--json", action="store_true", help="print the full report as JSON only")
    s = sub.add_parser("site", help="write the static HTML page")
    s.add_argument("--file", default=str(mapper.ROOT / "docs" / "index.html"))
    d = sub.add_parser("diff", help="compare two versions of one memo and list what the backlog must change")
    d.add_argument("old")
    d.add_argument("new")
    pl = sub.add_parser("plan", help="pack accepted stories into capacity-limited sprints, deadlines first")
    pl.add_argument("--capacity", type=int, default=8, help="job-size points one sprint can carry")
    pl.add_argument("--sprint-weeks", type=int, default=2)
    pl.add_argument("--sprints", type=int, default=4, help="how many sprints to plan ahead")
    pl.add_argument("--include-awaiting", action="store_true",
                    help="preview: also plan critic-passing stories still awaiting review")
    f = sub.add_parser("refresh", help="intake a revised memo: replace it in the corpus, re-run, carry decisions by citation")
    f.add_argument("new_memo", help="path to the revised memo file (same memo id)")
    g = sub.add_parser("ingest", help="turn a payer memo PDF into a memo file in the corpus (needs pypdf)")
    g.add_argument("pdf")
    g.add_argument("--id", required=True, help="memo id, for example PA-2027-09")
    g.add_argument("--title", required=True)
    g.add_argument("--topic", required=True, choices=KINDS)
    g.add_argument("--effective", default=None, help="YYYY-MM-DD")
    dg = sub.add_parser("digest", help="what needs attention today: decisions, blocks, deadlines, sprint risk")
    dg.add_argument("--days", type=int, default=45, help="window for 'effective soon'")
    lg = sub.add_parser("log", help="print the decision log; filter by story ids, reviewer, or newest entries")
    lg.add_argument("ids", nargs="*", help="only entries logged against these story ids")
    lg.add_argument("--reviewer", help="only entries by this reviewer")
    lg.add_argument("--last", type=int, help="only the newest N entries after filtering")
    cv = sub.add_parser("coverage", help="which rules, systems and obligation kinds the memos touch")
    sub.add_parser("demo", help="run and print the proposals plus eval; approves nothing")
    return p


def _state_path(out):
    return Path(out) / "review_state.json"


def _fresh(args, model=None):
    result = pipeline.run(args.memos, args.map, args.as_of, model)
    return result, gate.ReviewState(result.stories, result.memos_by_id)


def _loaded(args):
    memos = {m.id: m for m in load_corpus(args.memos)}
    return gate.ReviewState.load(_state_path(args.out), memos)


def _print_groups(state, result=None):
    g = state.groups()
    print(f"# {DISCLAIMER}")
    for key, title in (("accepted", "ACCEPTED"), ("awaiting", "AWAITING REVIEW"), ("blocked", "BLOCKED BY CRITIC"), ("declined", "DECLINED")):
        print(f"\n{title} ({len(g[key])})")
        for s in g[key]:
            print(f"  {s.id}  WSJF {s.wsjf['score']:<5} {s.title}  [{s.memo_id}#{s.sid}]")
    if result is not None and result.quarantined:
        print("\nQUARANTINED (instruction-like memo text, not turned into work)")
        for mid, sid, _t, pats in result.quarantined:
            print(f"  {mid}#{sid}  {', '.join(pats)}")


def _print_eval(report):
    print("\nEVAL (invented memos, hand-written gold answers; a regression check, not a benchmark)")
    for k, v in report["metrics"].items():
        print(f"  {k:<26} {v}")
    print(f"  {'critic mutants caught':<26} {report['counts']['mutants_caught']}/{report['counts']['mutants']}")
    print("  gates: " + ("PASS" if report["passed"] else "FAIL " + ", ".join(report["failures"])))


# commands that load the review state, change it and save it again
UPDATES = ("approve", "reject", "edit", "rescore", "reopen", "withdraw", "comment", "depends", "assign", "refresh")


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    try:
        lock = files.locked(_state_path(args.out)) if args.cmd in UPDATES else contextlib.nullcontext()
        with lock:
            return _dispatch(args, argv)
    except (MemoError, gate.GateError, ModelError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def _dispatch(args, argv) -> int:
    if args.cmd == "run":
        path = _state_path(args.out)
        already_exists = (f"review state already exists at {path}; choose a new --out directory "
                          "for a fresh run, or use refresh to revise a memo")
        if path.exists() or path.is_symlink():
            raise gate.GateError(already_exists)
        model = HTTPChatModel() if args.live else None
        result, state = _fresh(args, model)
        try:
            state.save(path, exclusive=True)
        except FileExistsError:
            raise gate.GateError(already_exists) from None
        print(f"{len(result.stories)} stories proposed from {len(result.memos)} memos; nothing is approved yet.")
        print(f"Saved {path}")
        _print_groups(state, result)
    elif args.cmd == "show":
        state = _loaded(args)
        if args.ids:
            for sid in args.ids:
                if sid not in state.stories:
                    raise gate.GateError(f"unknown story {sid}")
                print(render.story_card(state.stories[sid], state.status[sid], state.log))
                print()
        else:
            _print_groups(state)
    elif args.cmd == "approve":
        state = _loaded(args)
        for sid in args.ids:
            state.approve(sid, args.reviewer, args.override_critic)
        state.save(_state_path(args.out))
        for sid in args.ids:
            print(f"approved {sid} by {args.reviewer.strip()}")
    elif args.cmd == "reject":
        state = _loaded(args)
        dependents = state.reject(args.id, args.reviewer, args.reason)
        state.save(_state_path(args.out))
        print(f"declined {args.id} by {args.reviewer.strip()}")
        if dependents:
            print(f"still waiting on {args.id}: {', '.join(dependents)}; "
                  f"drop the link with depends --drop {args.id}, or reopen {args.id}")
    elif args.cmd == "reopen":
        state = _loaded(args)
        state.reopen(args.id, args.reviewer, args.reason)
        state.save(_state_path(args.out))
        print(f"reopened {args.id}; it awaits review again")
    elif args.cmd == "withdraw":
        state = _loaded(args)
        dependents = state.withdraw(args.id, args.reviewer, args.reason)
        state.save(_state_path(args.out))
        print(f"withdrew approval of {args.id}; it awaits review again")
        if dependents:
            print(f"still approved but waiting on {args.id}: {', '.join(dependents)}")
    elif args.cmd == "comment":
        state = _loaded(args)
        state.comment(args.id, args.reviewer, args.text)
        state.save(_state_path(args.out))
        print(f"comment recorded on {args.id}")
    elif args.cmd == "depends":
        state = _loaded(args)
        if not args.needs and not args.drop:
            raise gate.GateError("give --needs, --drop, or both")
        if args.needs:
            state.depends(args.id, args.reviewer, args.needs)
        if args.drop:
            state.undepend(args.id, args.reviewer, args.drop)
        state.save(_state_path(args.out))
        deps = state.stories[args.id].depends_on
        print(f"{args.id} depends on: {', '.join(deps) if deps else 'nothing'}")
    elif args.cmd == "assign":
        state = _loaded(args)
        if args.clear:
            state.unassign(args.id, args.reviewer)
            message = f"{args.id} is unassigned"
        else:
            state.assign(args.id, args.reviewer, args.to)
            message = f"assigned {args.id} to {state.stories[args.id].assignee}"
        state.save(_state_path(args.out))
        print(message)
    elif args.cmd == "edit":
        state = _loaded(args)
        state.edit(args.id, args.reviewer, args.field, args.value)
        state.save(_state_path(args.out))
        print(f"edited {args.id}.{args.field}; critic: {state.stories[args.id].critic['verdict']}")
    elif args.cmd == "rescore":
        state = _loaded(args)
        inputs = {}
        for item in args.sets:
            key, sep, value = item.partition("=")
            if not sep or not value.strip().isdigit():
                raise gate.GateError(f"--set takes INPUT=VALUE with a number, got {item!r}")
            inputs[key.strip().replace("-", "_")] = int(value.strip())
        state.rescore(args.id, args.reviewer, inputs, args.reason)
        state.save(_state_path(args.out))
        w = state.stories[args.id].wsjf
        shown = ", ".join(f"{k}={w[k]}" for k in gate.WSJF_INPUTS)
        print(f"rescored {args.id}: WSJF {w['score']} ({shown})")
    elif args.cmd == "export":
        result = pipeline.run(args.memos, args.map, args.as_of)
        state = _loaded(args)
        out = Path(args.out)
        (out / "backlog.md").write_text(render.backlog_md(state, result), encoding="utf-8")
        (out / "traceability.csv").write_text(render.trace_csv(state), encoding="utf-8")
        (out / "decision_log.md").write_text(render.log_md(state), encoding="utf-8")
        (out / "sprint_plan.md").write_text(render.plan_md(state, start=result.as_of), encoding="utf-8")
        (out / "digest.md").write_text(render.digest_md(state, result.as_of), encoding="utf-8")
        print(f"wrote backlog.md, traceability.csv, decision_log.md, sprint_plan.md, digest.md in {out}")
    elif args.cmd == "eval":
        result, _ = _fresh(args)
        report = evalrun.evaluate(result)
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            _print_eval(report)
        return 0 if report["passed"] else 1
    elif args.cmd == "site":
        result, state = _fresh(args)
        report = evalrun.evaluate(result)
        Path(args.file).parent.mkdir(parents=True, exist_ok=True)
        Path(args.file).write_text(render.site_html(state, result, report, mapper.load_map(args.map)), encoding="utf-8")
        print(f"wrote {args.file}")
    elif args.cmd == "diff":
        from . import diff as memodiff
        old = parse_memo(Path(args.old).read_text(encoding="utf-8"), source=args.old)
        new = parse_memo(Path(args.new).read_text(encoding="utf-8"), source=args.new)
        print(memodiff.render_text(memodiff.diff_memos(old, new, mapper.load_map(args.map))))
    elif args.cmd == "plan":
        state = _loaded(args)
        g = state.groups()
        stories, preview = list(g["accepted"]), False
        if args.include_awaiting:
            stories += g["awaiting"]  # proposed stories the critic passed
            preview = True
        if not stories:
            print("No accepted stories to plan. Approve some first, or preview with --include-awaiting.")
        else:
            print(planner.render_text(
                planner.plan(stories, args.capacity, args.sprint_weeks, args.sprints, start=args.as_of),
                preview=preview))
    elif args.cmd == "refresh":
        report = revision.refresh(args.memos, args.map, _state_path(args.out), args.new_memo, args.as_of)
        print(revision.render_text(report))
    elif args.cmd == "ingest":
        text = pdf.extract_text(args.pdf)
        head = f"ID: {args.id}\nTitle: {args.title}\nTopic: {args.topic}\n"
        if args.effective:
            head += f"Effective: {args.effective}\n"
        memo_text = head + "---\n" + text
        memo = parse_memo(memo_text, source=args.pdf)  # validate before writing anything
        folder = Path(args.memos)
        existing = {parse_memo(p.read_text(encoding="utf-8"), source=p.name).id
                    for p in sorted(folder.glob("*.txt"))}
        if memo.id in existing:
            raise MemoError(f"memo id {memo.id} is already in the corpus; use refresh for a revision")
        target = folder / f"{memo.id}.txt"
        files.write_bytes(target, memo_text.encode("utf-8"), exclusive=True)
        print(f"wrote {target} ({len(memo.sentences)} sentences) from {args.pdf}")
        if memo.flagged:
            held = ", ".join(f"{memo.id}#{sid}" for sid in sorted(memo.flagged))
            print(f"guard quarantined instruction-like text ({held}); it never becomes work")
        print("run the crew with: python -m policypilot run")
    elif args.cmd == "digest":
        state = _loaded(args)
        print(digest.render_text(digest.build(state, args.as_of, args.days)))
    elif args.cmd == "log":
        state = _loaded(args)
        for sid in args.ids:
            if sid not in state.stories:
                raise gate.GateError(f"unknown story {sid}")
        if args.last is not None and args.last < 1:
            raise gate.GateError("--last must be at least 1")
        print(render.log_text(state.log, ids=args.ids, reviewer=args.reviewer, last=args.last))
    elif args.cmd == "coverage":
        result = pipeline.run(args.memos, args.map, args.as_of)
        print(coverage.render_text(coverage.build(result, mapper.load_map(args.map))))
    elif args.cmd == "demo":
        result, state = _fresh(args)
        _print_groups(state, result)
        _print_eval(evalrun.evaluate(result))
        print("\nNothing is accepted. Approve with: python -m policypilot approve S-01 --reviewer YOUR_NAME")
    return 0


if __name__ == "__main__":
    sys.exit(main())
