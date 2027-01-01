"""Human approval gate. Nothing is accepted until a named reviewer approves it.

Every approve, reject and edit lands in an append-only decision log.
"""
from __future__ import annotations

import datetime
import json
from dataclasses import asdict
from pathlib import Path

from . import critic, files
from .models import Story

EDITABLE = ("title", "want", "benefit")

STATUSES = ("proposed", "approved", "declined")

WSJF_INPUTS = ("business_value", "time_criticality", "risk_reduction", "job_size")


class GateError(ValueError):
    pass


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


class ReviewState:
    def __init__(self, stories, memos_by_id, clock=_now):
        self.stories = {s.id: s for s in stories}
        self.order = [s.id for s in stories]
        self.status = {s.id: "proposed" for s in stories}
        self.log = []
        self.memos_by_id = memos_by_id
        self._clock = clock

    def _story(self, sid: str) -> Story:
        if sid not in self.stories:
            raise GateError(f"unknown story {sid}")
        return self.stories[sid]

    def _log(self, action, sid, reviewer, detail=""):
        self.log.append(
            {"seq": len(self.log) + 1, "at": self._clock(), "action": action,
             "story": sid, "reviewer": reviewer, "detail": detail}
        )

    @staticmethod
    def _need_reviewer(reviewer):
        if not reviewer or not reviewer.strip():
            raise GateError("a named reviewer is required")
        return reviewer.strip()

    def approve(self, sid, reviewer, override_reason=None):
        reviewer = self._need_reviewer(reviewer)
        story = self._story(sid)
        if self.status[sid] != "proposed":
            raise GateError(f"{sid} is already {self.status[sid]}")
        blocked = story.critic["verdict"] == "reject"
        if blocked and not (override_reason and override_reason.strip()):
            raise GateError(
                f"{sid} was rejected by the critic ({', '.join(story.critic['reasons'])}); "
                "approving needs an override reason"
            )
        self.status[sid] = "approved"
        self._log("approve", sid, reviewer, f"critic override: {override_reason.strip()}" if blocked else "")

    def reject(self, sid, reviewer, reason):
        reviewer = self._need_reviewer(reviewer)
        self._story(sid)
        if not (reason and reason.strip()):
            raise GateError("a reason is required to reject")
        if self.status[sid] != "proposed":
            raise GateError(f"{sid} is already {self.status[sid]}")
        self.status[sid] = "declined"
        self._log("reject", sid, reviewer, reason.strip())
        # these can no longer be planned until the link is dropped or sid reopened
        return [i for i in self.order
                if self.status[i] != "declined" and sid in self.stories[i].depends_on]

    def edit(self, sid, reviewer, field_name, value):
        reviewer = self._need_reviewer(reviewer)
        story = self._story(sid)
        if field_name not in EDITABLE:
            raise GateError(f"only {', '.join(EDITABLE)} can be edited")
        if self.status[sid] != "proposed":
            raise GateError(f"{sid} is already {self.status[sid]}")
        if not value.strip():
            raise GateError("new value is empty")
        value = " ".join(value.split())  # one line: exports put each field on its own row
        old = getattr(story, field_name)
        setattr(story, field_name, value)
        story.critic = critic.review(story, self.memos_by_id)  # edits get re-checked
        self._log("edit", sid, reviewer, f"{field_name}: {old!r} -> {value!r}; critic {story.critic['verdict']}")

    def rescore(self, sid, reviewer, inputs, reason):
        """Change a story's WSJF inputs with a logged reason, and re-rank the backlog.

        The prioritizer's inputs are invented assumptions; a reviewer who
        disagrees with one should be able to say so and have the backlog
        reflect it. Only proposed stories can be rescored, the reason is
        required, and the change lands in the decision log.
        """
        reviewer = self._need_reviewer(reviewer)
        story = self._story(sid)
        if self.status[sid] != "proposed":
            raise GateError(f"{sid} is already {self.status[sid]}")
        if not (reason and reason.strip()):
            raise GateError("a reason is required to rescore")
        if not inputs:
            raise GateError("no WSJF inputs given")
        bad = set(inputs) - set(WSJF_INPUTS)
        if bad:
            raise GateError(f"unknown WSJF input(s): {', '.join(sorted(bad))}; use {', '.join(WSJF_INPUTS)}")
        for key, value in inputs.items():
            if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 13:
                raise GateError(f"{key} must be an integer from 1 to 13 (invented scale)")
        w = story.wsjf
        before = {k: w[k] for k in WSJF_INPUTS}
        w.update(inputs)
        w["score"] = round((w["business_value"] + w["time_criticality"] + w["risk_reduction"]) / w["job_size"], 2)
        changes = ", ".join(f"{k} {before[k]}->{inputs[k]}" for k in inputs)
        self._log("rescore", sid, reviewer, f"{changes}; reason: {reason.strip()}")
        self.order = [s.id for s in sorted((self.stories[i] for i in self.order),
                                           key=lambda s: (-s.wsjf["score"], s.id))]
        return before

    def reopen(self, sid, reviewer, reason):
        """Bring a declined story back to proposed. Decisions are reversible,
        but never silently: the reason is required and the reopen is logged."""
        reviewer = self._need_reviewer(reviewer)
        self._story(sid)
        if self.status[sid] != "declined":
            hint = " (use withdraw to take back an approval)" if self.status[sid] == "approved" else ""
            raise GateError(f"only declined stories can be reopened; {sid} is {self.status[sid]}{hint}")
        if not (reason and reason.strip()):
            raise GateError("a reason is required to reopen")
        self.status[sid] = "proposed"
        self._log("reopen", sid, reviewer, reason.strip())

    def withdraw(self, sid, reviewer, reason):
        """Take back an approval so the story needs a fresh decision, logged.

        Returns the ids of approved stories that depend on this one. They stay
        approved; the planner reports them as blocked until this is re-approved.
        """
        reviewer = self._need_reviewer(reviewer)
        self._story(sid)
        if self.status[sid] != "approved":
            raise GateError(f"only approved stories can be withdrawn; {sid} is {self.status[sid]}")
        if not (reason and reason.strip()):
            raise GateError("a reason is required to withdraw an approval")
        self.status[sid] = "proposed"
        self._log("withdraw", sid, reviewer, reason.strip())
        return [i for i in self.order
                if self.status[i] == "approved" and sid in self.stories[i].depends_on]

    def depends(self, sid, reviewer, needs):
        """Declare that a story needs others to finish first. Cycles,
        self-dependencies and dependencies on declined stories are rejected;
        every link is logged. Only proposed stories change."""
        reviewer = self._need_reviewer(reviewer)
        story = self._story(sid)
        if self.status[sid] != "proposed":
            raise GateError(f"{sid} is already {self.status[sid]}")
        if not needs:
            raise GateError("no dependencies given")
        for d in needs:
            self._story(d)
            if d == sid:
                raise GateError("a story cannot depend on itself")
            if self.status[d] == "declined":
                raise GateError(f"{d} is declined; reopen it before depending on it")
            if self._reaches(d, sid):
                raise GateError(f"depending on {d} would create a cycle")
        new = []
        for d in needs:
            if d not in story.depends_on and d not in new:
                story.depends_on.append(d)
                new.append(d)
        self._log("depends", sid, reviewer,
                  f"needs {', '.join(new)}" if new else "already depended on every id given")
        return new

    def undepend(self, sid, reviewer, needs):
        """Drop dependency links from a proposed story, logged."""
        reviewer = self._need_reviewer(reviewer)
        story = self._story(sid)
        if self.status[sid] != "proposed":
            raise GateError(f"{sid} is already {self.status[sid]}")
        if not needs:
            raise GateError("no dependencies given")
        missing = [d for d in needs if d not in story.depends_on]
        if missing:
            raise GateError(f"{sid} does not depend on {', '.join(missing)}")
        story.depends_on = [d for d in story.depends_on if d not in needs]
        self._log("undepend", sid, reviewer, f"dropped {', '.join(needs)}")

    def _reaches(self, start, target):
        """True when start can reach target by following depends_on edges."""
        seen, stack = set(), [start]
        while stack:
            cur = stack.pop()
            if cur == target:
                return True
            if cur in seen or cur not in self.stories:
                continue
            seen.add(cur)
            stack.extend(self.stories[cur].depends_on)
        return False

    def assign(self, sid, reviewer, assignee):
        """Route a proposed story to the reviewer who should decide it, logged."""
        reviewer = self._need_reviewer(reviewer)
        story = self._story(sid)
        if self.status[sid] != "proposed":
            raise GateError(f"{sid} is already {self.status[sid]}")
        if not (assignee and assignee.strip()):
            raise GateError("an assignee is required")
        story.assignee = assignee.strip()
        self._log("assign", sid, reviewer, f"-> {story.assignee}")

    def unassign(self, sid, reviewer):
        """Remove a proposed story's assignment, logged."""
        reviewer = self._need_reviewer(reviewer)
        story = self._story(sid)
        if self.status[sid] != "proposed":
            raise GateError(f"{sid} is already {self.status[sid]}")
        if not story.assignee:
            raise GateError(f"{sid} is not assigned")
        old, story.assignee = story.assignee, None
        self._log("unassign", sid, reviewer, f"was {old}")

    def comment(self, sid, reviewer, text):
        """Record a reviewer remark on a story without changing its state.

        Reviewers think out loud: questions, context from a payer call, a
        pointer to a related story. Comments land in the decision log and
        show on the full card, so the next reviewer sees the conversation.
        """
        reviewer = self._need_reviewer(reviewer)
        self._story(sid)
        if not (text and text.strip()):
            raise GateError("comment text is empty")
        self._log("comment", sid, reviewer, text.strip())

    def note(self, action, sid, reviewer, detail=""):
        """Append a non-decision event (for example a memo refresh) to the log."""
        self._log(action, sid, self._need_reviewer(reviewer), detail)

    def groups(self):
        out = {"accepted": [], "awaiting": [], "blocked": [], "declined": []}
        for sid in self.order:
            story, st = self.stories[sid], self.status[sid]
            if st == "approved":
                out["accepted"].append(story)
            elif st == "declined":
                out["declined"].append(story)
            elif story.critic["verdict"] == "reject":
                out["blocked"].append(story)
            else:
                out["awaiting"].append(story)
        return out

    def to_dict(self):
        return {
            "stories": [asdict(self.stories[i]) for i in self.order],
            "status": self.status,
            "log": self.log,
        }

    def save(self, path, *, exclusive=False):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.to_dict(), indent=2)
        files.write_bytes(path, payload.encode("utf-8"), exclusive=exclusive)

    @classmethod
    def load(cls, path, memos_by_id, clock=_now):
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            stories = [Story(**d) for d in data["stories"]]
            state = cls(stories, memos_by_id, clock)
            state.status = dict(data["status"])
            state.log = list(data["log"])
            # a hand-edited or merged file must not fail later, or drop a story unnoticed
            if (len(state.stories) != len(stories) or set(state.status) != set(state.stories)
                    or any(v not in STATUSES for v in state.status.values())):
                raise ValueError("stories and statuses do not match")
        except FileNotFoundError:
            raise GateError(f"no review state at {path}; run `python -m policypilot run` first") from None
        except (KeyError, TypeError, ValueError):
            raise GateError(f"review state at {path} is unreadable; restore a backup or run with a new --out directory") from None
        return state
