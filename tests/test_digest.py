from pathlib import Path

import pytest

from policypilot import cli, digest, gate, pipeline, prioritizer, render
from policypilot.models import Story

AS_OF = "2027-01-15"


def mk(sid, effective=None, n_systems=1, kind="appeals"):
    s = Story(
        id=sid, oid="M-1#S1", memo_id="M-1", sid="S1",
        quote="Appeals must be filed within 60 days.", kind=kind,
        title=f"Story {sid}", persona="appeals analyst", want="w", benefit="b",
        criteria=["Given a case, When it is filed, Then it is on time",
                  "Given a case, When it is late, Then it is flagged"],
        systems=["sys"] * n_systems, rules=["R1"], effective=effective,
    )
    s.wsjf = prioritizer.score(s, AS_OF)
    s.critic = {"verdict": "pass", "reasons": []}
    return s


def state_of(*stories, clock=lambda: "2027-01-15T00:00:00+00:00"):
    return gate.ReviewState(list(stories), {}, clock)


def cli_run(tmp_path):
    out = str(tmp_path / "out")
    assert cli.main(["--out", out, "run"]) == 0
    return out


def test_fresh_run_asks_for_decisions_only():
    result = pipeline.run()
    st = gate.ReviewState(result.stories, result.memos_by_id)
    r = digest.build(st, AS_OF)
    assert len(r["awaiting"]) == 20
    assert r["blocked"] == [] and r["overridden"] == [] and r["sprint_risk"] == []
    text = digest.render_text(r)
    assert "DECIDE (20)" in text and "EFFECTIVE SOON" not in text


def test_blocked_and_override_buckets():
    st = state_of(mk("S-01"), mk("S-02"))
    st.edit("S-01", "V", "want", "the checker to flag visits older than 999 hours")  # critic now rejects
    st.approve("S-01", "V", override_reason="number confirmed with payer by phone")
    r = digest.build(st, AS_OF)
    assert [s.id for s in r["overridden"]] == ["S-01"] and r["blocked"] == []
    st2 = state_of(mk("S-01"))
    st2.edit("S-01", "V", "want", "the checker to flag visits older than 999 hours")
    r2 = digest.build(st2, AS_OF)
    assert [s.id for s in r2["blocked"]] == ["S-01"]
    text = digest.render_text(r2)
    assert "UNBLOCK (1)" in text and "invented-number" in text


def test_deadline_buckets_split_by_date():
    past = mk("S-01", effective="2027-01-01")
    soon = mk("S-02", effective="2027-02-01")
    far = mk("S-03", effective="2027-09-01")
    st = state_of(past, soon, far)
    for sid in ("S-01", "S-02", "S-03"):
        st.approve(sid, "V")
    r = digest.build(st, AS_OF, soon_days=45)
    assert [s.id for s, _d in r["in_effect"]] == ["S-01"]
    assert [s.id for s, _d in r["soon"]] == ["S-02"]
    assert r["declined_coming"] == []
    text = digest.render_text(r)
    assert "ALREADY IN EFFECT (1)" in text and "in 17 days" in text


def test_soon_window_is_configurable_and_validated():
    soon = mk("S-02", effective="2027-02-01")
    st = state_of(soon)
    st.approve("S-02", "V")
    assert digest.build(st, AS_OF, soon_days=10)["soon"] == []
    assert [s.id for s, _d in digest.build(st, AS_OF, soon_days=20)["soon"]] == ["S-02"]
    with pytest.raises(ValueError, match="soon window"):
        digest.build(st, AS_OF, soon_days=-1)


def test_declined_but_coming_is_flagged():
    st = state_of(mk("S-01", effective="2027-03-01"), mk("S-02", effective="2027-01-01"))
    st.reject("S-01", "V", "out of scope")
    st.reject("S-02", "V", "already handled")
    r = digest.build(st, AS_OF)
    assert [s.id for s, _d in r["declined_coming"]] == ["S-01"]
    assert "DECLINED, STILL COMING (1)" in digest.render_text(r)


def test_sprint_risk_comes_from_the_planner():
    big1 = mk("S-01", n_systems=3, effective="2027-01-29")
    big2 = mk("S-02", n_systems=3, effective="2027-01-29")
    st = state_of(big1, big2)
    st.approve("S-01", "V")
    st.approve("S-02", "V")
    r = digest.build(st, AS_OF)
    assert [s.id for s, _why in r["sprint_risk"]] == ["S-02"]


def test_quiet_digest_when_nothing_needs_attention():
    st = state_of(mk("S-01", effective="2027-01-01"))
    st.reject("S-01", "V", "superseded")
    text = digest.render_text(digest.build(st, AS_OF))
    assert "Nothing needs attention" in text


def test_cli_digest_needs_run_first(tmp_path, capsys):
    assert cli.main(["--out", str(tmp_path / "none"), "digest"]) == 2
    assert "run" in capsys.readouterr().err


def test_cli_digest_and_export(tmp_path, capsys):
    out = cli_run(tmp_path)
    assert cli.main(["--out", out, "digest"]) == 0
    text = capsys.readouterr().out
    assert "DIGEST as of 2027-01-15" in text and "DECIDE (20)" in text
    assert cli.main(["--out", out, "approve", "S-07", "--reviewer", "V"]) == 0
    assert cli.main(["--out", out, "digest", "--days", "45"]) == 0
    text = capsys.readouterr().out
    assert "DECIDE (19)" in text and "EFFECTIVE SOON (1)" in text  # S-07: MOD-2027-03, 31 days out
    assert cli.main(["--out", out, "export"]) == 0
    md = Path(out, "digest.md").read_text(encoding="utf-8")
    assert "# Backlog digest" in md and "## Decide (19)" in md and "S-07" in md


def test_sprint_risk_uses_the_digest_date_not_the_saved_score_date():
    story = mk("S-01", effective="2027-02-01")
    st = state_of(story)
    st.approve(story.id, "V")
    assert digest.build(st, AS_OF)["sprint_risk"] == []
    as_of = "2027-01-25"
    report = digest.build(st, as_of)
    assert [s.id for s, _why in report["sprint_risk"]] == [story.id]
    assert "SPRINT RISK (1)" in digest.render_text(report)
    assert "## Sprint risk (1)" in render.digest_md(st, as_of)
    assert story.wsjf["as_of"] == AS_OF


def test_digest_surfaces_accepted_stories_blocked_by_dependencies():
    work, prerequisite = mk("S-01"), mk("S-02")
    st = state_of(work, prerequisite)
    st.depends(work.id, "V", [prerequisite.id])
    st.approve(work.id, "V")
    st.reject(prerequisite.id, "V", "not this quarter")
    report = digest.build(st, AS_OF)
    assert report["sprint_risk"] == []
    [(blocked, reason)] = report["dependency_blocked"]
    assert blocked.id == work.id and prerequisite.id in reason
    text, md = digest.render_text(report), render.digest_md(st, AS_OF)
    assert "DEPENDENCY BLOCKED (1)" in text and "## Dependency blocked (1)" in md
    assert work.id in text and prerequisite.id in text
    assert work.id in md and prerequisite.id in md
    assert "Nothing needs attention" not in text and "Nothing needs attention" not in md
