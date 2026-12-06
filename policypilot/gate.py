"""Human approval gate. Nothing is accepted until a named reviewer approves it.

Every approve, reject and edit lands in an append-only decision log.
"""
from __future__ import annotations

import datetime
import json
from dataclasses import asdict
from pathlib import Path

from . import critic
from .models import Story

EDITABLE = ("title", "want", "benefit")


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

    def edit(self, sid, reviewer, field_name, value):
        reviewer = self._need_reviewer(reviewer)
        story = self._story(sid)
        if field_name not in EDITABLE:
            raise GateError(f"only {', '.join(EDITABLE)} can be edited")
        if self.status[sid] != "proposed":
            raise GateError(f"{sid} is already {self.status[sid]}")
        if not value.strip():
            raise GateError("new value is empty")
        old = getattr(story, field_name)
        setattr(story, field_name, value.strip())
        story.critic = critic.review(story, self.memos_by_id)  # edits get re-checked
        self._log("edit", sid, reviewer, f"{field_name}: {old!r} -> {value.strip()!r}; critic {story.critic['verdict']}")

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

    def save(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path, memos_by_id, clock=_now):
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            stories = [Story(**d) for d in data["stories"]]
            state = cls(stories, memos_by_id, clock)
            state.status = dict(data["status"])
            state.log = list(data["log"])
        except FileNotFoundError:
            raise GateError(f"no review state at {path}; run `python -m policypilot run` first") from None
        except (KeyError, TypeError, ValueError):
            raise GateError(f"review state at {path} is unreadable; run again to rebuild it") from None
        return state
