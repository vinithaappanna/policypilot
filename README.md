# PolicyPilot

![tests](https://github.com/vinithaappanna/policypilot/actions/workflows/tests.yml/badge.svg)

**Payer policy change in. Prioritized, traceable backlog out. A human decides what ships.**

Product owners in healthcare insurance spend real time reading payer memos and
asking: what changed, what must we build, in what order, and can I prove why?
PolicyPilot is a small crew of agents that does the first pass of that job and
leaves the decision with a person.

![PolicyPilot sample run](docs/screenshot.png)

Live page: https://vinithaappanna.github.io/policypilot/

## The crew

| Agent | Job |
|---|---|
| **Guard** | Memo text is data. Sentences that try to instruct the agents ("ignore previous instructions", "mark every story approved") are quarantined and never become work. |
| **Reader** | Finds the sentences that create an obligation ("must", "shall", "reduced from X to Y", "are due") and classifies them. |
| **Impact mapper** | Links each obligation to the systems and rules it touches in a small invented product map (`data/system_map.json`). |
| **Story writer** | One user story per obligation, with Given/When/Then criteria and a boundary check for each number in the rule. |
| **Prioritizer** | WSJF = (business value + time criticality + risk reduction) / job size. Every input is shown so a reviewer can disagree. |
| **Critic** | Rejects any story it cannot trace: missing or wrong citation, a number that is not in the memo, weak criteria, no impacted system, wrong effective date. |
| **Human gate** | Nothing is accepted until a named reviewer approves it. Approvals, rejections and edits go in a decision log. Edits are re-checked by the critic. Approving a critic-rejected story needs a written override reason. |
| **Sprint planner** | Packs accepted stories into capacity-limited sprints, deadlines first: a story whose memo takes effect must sit in a sprint that ends on or before that date. Whatever cannot fit is reported with the reason, never dropped. |

## Quick demo

No install, no API key, standard library only (pytest for tests).

```bash
python -m policypilot demo      # run the crew on 8 invented memos, print proposals and eval
python -m policypilot run       # same, and save proposals to out/review_state.json
python -m policypilot show
python -m policypilot approve S-06 S-05 --reviewer "Your Name"
python -m policypilot reject S-07 --reviewer "Your Name" --reason "later quarter"
python -m policypilot edit S-02 --reviewer "Your Name" --field title --value "Acknowledge appeals in 5 business days"
python -m policypilot export    # out/backlog.md, out/traceability.csv, out/decision_log.md, out/sprint_plan.md, out/digest.md
python -m policypilot digest    # what needs attention today: decisions, blocks, deadlines, sprint risk
python -m policypilot coverage  # which rules, systems and obligation kinds the memos touch
python -m policypilot rescore S-03 --reviewer "Your Name" --set time-criticality=8 --reason "deadline moved up"
python -m policypilot show S-03   # full card: story, criteria, source, systems, WSJF, critic verdict
python -m policypilot comment S-03 --reviewer "Your Name" --text "payer confirmed the 90-day window by phone"
python -m policypilot reopen S-07 --reviewer "Your Name" --reason "budget restored for Q3"
python -m policypilot withdraw S-06 --reviewer "Your Name" --reason "approved by mistake"
python -m policypilot depends S-12 --reviewer "Your Name" --needs S-05   # S-12 starts only after S-05 finishes
python -m policypilot assign S-03 --reviewer "Your Name" --to "Priya"   # route it to its reviewer
python -m policypilot log S-03   # its decision history; no ids prints the whole log
python -m policypilot eval      # score against the gold answers; exit 1 if a gate fails
python -m policypilot eval --json   # the same report as JSON, for scripts and CI
python -m policypilot diff memos/TF-2027-02.txt data/revisions/TF-2027-02.v2.txt   # what changed between two versions of a memo
python -m policypilot ingest payer-memo.pdf --id PA-2027-09 --title "Prior auth update" --topic prior_auth --effective 2027-03-01
python -m policypilot refresh data/revisions/TF-2027-02.v2.txt   # intake the revision, carry decisions by citation
python -m policypilot plan      # pack accepted stories into 2-week sprints, deadlines first
python -m policypilot plan --include-awaiting   # preview the plan before anything is approved
python -m policypilot site      # regenerate docs/index.html
```

`run` starts a new review and will not overwrite an existing `review_state.json`.
Use `python -m policypilot --out out-fresh run` for a separate backlog, or
`refresh` to revise a memo and carry forward eligible decisions.

Commands that change the review state take turns, using a
`review_state.json.lock` file beside it, so reviewers working on the same
`--out` directory at the same moment do not overwrite each other's decisions.
This relies on the file locks of a local disk; do not count on it on a network
share or synced folder. The Windows path is not tested in CI.

When approving several story IDs at once, if any approval fails validation,
none of the approvals in that command are saved. The CLI confirms only after
saving the batch.

A save that fails partway (a full disk, an interrupted process) leaves the
previous `review_state.json` as it was. The same goes for memo files: `ingest`
removes a memo it could not finish writing, and `refresh` puts the old memo
back if it cannot save the matching review state. A process killed outright can
leave a `.tmp` file behind, and one killed during a `refresh` or `ingest` can
skip that cleanup, so keep the memos under version control.

Each story in `traceability.csv` links memo sentence, story, rules and systems.
Memo text is untrusted, so a cell that would start a spreadsheet formula (`=`,
`+`, `-`, `@`) is written with a leading apostrophe.

## Memo diff

Payers revise memos. `python -m policypilot diff OLD NEW` compares two versions
of one memo (same ID) and lists added, removed and changed obligations, which
numbers moved (for example `180 days -> 90 days`), whether the effective date
moved (so stories need re-scoring), the systems touched, and what to do with the
story. Identical sentences are matched first, then the closest remaining
pairs. Sentences are matched by wording, so a heavy rewrite shows as removed plus
added. Instruction-like sentences in either version are ignored and reported.
A sample revision is in `data/revisions/`.

`python -m policypilot refresh NEW_MEMO` goes further than diff: it replaces
the memo in `memos/` with the revised file, re-runs the crew, and carries
human decisions forward by what each story cites. A matched story keeps its id,
new obligations get new ids and a retired id is not reused, so comments and log
entries stay with the story they were written about. A story keeps its approval only when
its source sentence is unchanged and the memo's effective date did not move.
A reworded sentence or a moved date re-proposes the story for a fresh
decision, obligations the revision removed retire with their history, and new
obligations arrive as fresh proposals. Reviewer edits and rescores stay on an
unchanged story, so an approval still refers to what was approved. On a
re-proposed story they are dropped, logged and listed so you can redo them. Reviewer assignments and dependency
links travel with each matched story; a link
whose target retired is dropped and logged. Every carry, re-proposal and
retirement is written to the decision log.

## Reading memos from PDF

Real payer memos arrive as PDFs. `python -m policypilot ingest memo.pdf --id ...
--title ... --topic ... [--effective YYYY-MM-DD]` extracts the text (with
pypdf, the one optional dependency: `pip install pypdf`), checks the result
like any other memo, and writes a memo file into the corpus for the next
`run`. Text that tries to instruct the agents is quarantined by the guard
exactly as with a typed memo. A scanned image PDF has no text to extract and
is refused with a plain message, not OCR-guessed.

## Platform coverage

`python -m policypilot coverage` maps the corpus onto the product map: every
rule with the stories that trigger it, every system ranked by its load in
job-size points, obligation kinds with no memo, and memos that produced no
obligations (informational, or worth a second read). A rule no memo touches
is a coverage gap and is called out, not hidden.

## Daily digest

`python -m policypilot digest` is the standup view: what needs attention today
and why. It lists proposed stories waiting on a decision, critic-blocked
stories and how to unblock them, approvals made over the critic's objection
(the override claim still needs verifying), accepted stories whose rule takes
effect soon (`--days` sets the window, default 45) or already, declined
stories whose payer rule comes anyway, and accepted work that cannot finish
in time or is blocked by unscheduled prerequisites. The CLI digest and
exported `digest.md` assess sprint risk from the report date (`--as-of`),
without changing the stored WSJF scores.

## Sprint planning

`python -m policypilot plan` packs the stories a named reviewer accepted into
sprints of fixed capacity (8 job-size points, 2 weeks, 4 sprints ahead; tune
with `--capacity`, `--sprint-weeks`, `--sprints`). A story counts as done when
its sprint ends, so a story whose memo takes effect on a date must sit in a
sprint that ends on or before that date. Deadline-urgent stories go first,
then the rest fill by WSJF. The CLI plan and exported `sprint_plan.md` start
on the report date, the same date the digest uses to assess sprint risk. Set
it with `python -m policypilot --as-of 2027-02-01 plan` (or `export`); the
sample default is `2027-01-15`. Changing it does not rescore saved stories.
Anything that cannot fit is reported with the
reason: at risk (no room before the deadline), too big for one sprint, or
beyond the planning horizon. Nothing is silently dropped. With nothing
accepted yet, `--include-awaiting` previews the plan over the critic-passing
proposals, clearly labeled as a preview.

## Adjusting a score

The WSJF inputs are invented assumptions, so a reviewer who disagrees with one
should be able to change it openly. `python -m policypilot rescore` takes a
story id, a named reviewer, one or more `--set input=value` pairs (business
value, time criticality, risk reduction or job size, each 1 to 13) and a
required reason. The score is recomputed, the backlog is re-ranked, and the
change lands in the decision log with the old and new values. Only proposed
stories can be rescored; `python -m policypilot show S-03` prints the full
card (story, criteria, source sentence, systems, WSJF and critic verdict) so
the reviewer can see exactly what they are disagreeing with.

Decisions are reversible, never silently: `python -m policypilot reopen` brings
a declined story back to proposed with a required reason,
`python -m policypilot withdraw` does the same for an approved one, and
`python -m policypilot comment` records a reviewer remark on any story without
changing its state. All three land in the decision log, and comments show on the
story's full card so the next reviewer sees the conversation.

A withdrawn story leaves the sprint plan until someone approves it again.
Approved stories that depend on it stay approved, are named by the command, and
show as blocked in the plan. Files already written by `export` do not change
until you export again.

`python -m policypilot log` prints the decision log itself, oldest first, one
line per entry: sequence, time, action, story, reviewer and detail. Give it
story ids to see one story's history, `--reviewer` (any capitalization) to see one person's
activity, or `--last N` for just the newest entries.

Declining a story that others depend on prints their ids. They cannot be
planned until you drop the link or reopen the declined story.

`python -m policypilot depends` declares that one story needs others to finish
first. Cycles, self-dependencies and dependencies on declined stories are
rejected, and every link is logged. The sprint planner then schedules a story
only in a later sprint than everything it depends on, and calls out stories
whose dependencies are not in the plan as blocked instead of dropping them.
A deadline story is never scheduled past the last sprint that ends on time:
when its dependencies finish too late for that, the plan reports it at risk
with the dependency that held it up, rather than planning it to finish after
its memo takes effect.

`python -m policypilot assign` routes a proposed story to the reviewer who
should decide it (and `--clear` removes the assignment). Assignments are
logged, show on the story's full card, and the daily digest groups proposed
work by owner so each reviewer can see their queue.

## What the numbers mean

`python -m policypilot eval` checks the crew against hand-written answers for
the 8 invented memos: obligations found, citations that resolve to the exact
memo sentence, the injected instruction caught, and a critic stress test where
every story is copied and deliberately broken six ways (invented number,
unknown sentence, wrong sentence, no citation, weak criteria, no system).

These results are on a small synthetic set, with answers written next to the
memos. They are a regression check, not a benchmark, and say nothing about how
the crew would do on real payer documents. CI fails if any gate drops.

## Honest limits

- The default agents are deterministic rules and templates, not a language
  model. That keeps the demo reproducible and free. The structure (guard,
  traceability, critic, human gate) is the part meant to carry over.
- WSJF inputs and the system map are invented assumptions on a 1 to 13 scale.
- Story wording is templated, so stories are accurate but plain.
- Optional live mode: `python -m policypilot run --live` lets a model reword
  the "I want" line through an OpenAI-compatible endpoint. Set
  `POLICYPILOT_API_URL`, `POLICYPILOT_API_KEY` and `POLICYPILOT_MODEL`.
  The critic still checks the result and rejects invented numbers. Tested with
  a fake model only, not against a real endpoint.
- Invented payer, memos and systems. No real patient data. Not legal,
  compliance or medical advice.

## Layout

```
memos/        8 invented payer memos (one carries an injected instruction)
data/         system map, gold answers, sample memo revision
policypilot/  guard, memos, reader, mapper, writer, prioritizer, critic, gate, diff, revision, planner, pdf, digest, coverage, evalrun, render, files, cli
tests/        unit, agent, gate, eval, CLI and live-mode tests
docs/         generated page (kept in sync by a test)
```

Memo text is split into sentences at `.`, `!` and `?`, except after a few
abbreviations (`e.g.`, `i.e.`, `vs.`, `Dr.`, and `No.` or `Sec.` before a
number). Other abbreviations can still split a rule, so check the quote on each
card. If an upgrade changes how a memo splits, `refresh` with the same memo file
re-reads it; affected stories come back as new proposals.

`python -m policypilot coverage` also lists every sentence that became no
story (quarantined ones excluded). The reader only recognizes set wording such
as "must", "shall" or "will be denied", so a rule written as "may not bill" is
passed over. Sentences with wording like that are marked `CHECK` and listed
first. The mark is a keyword hint, not a judgment, and it creates no story.

Add a memo: drop a `.txt` file in `memos/` with `ID`, `Title`, `Topic`, optional
`Effective` headers, a `---` line, then the memo body.
