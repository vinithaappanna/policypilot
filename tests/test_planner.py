from pathlib import Path

import pytest

from policypilot import cli, planner, prioritizer, render
from policypilot.models import Story

AS_OF = "2027-01-15"


def mk(sid, kind="appeals", n_systems=1, effective=None, denied=False):
    quote = "Appeals must be filed within 60 days or the claim will be denied." if denied else \
        "Appeals must be filed within 60 days."
    s = Story(
        id=sid, oid="M-1#S1", memo_id="M-1", sid="S1", quote=quote, kind=kind,
        title=f"Story {sid}", persona="appeals analyst", want="w", benefit="b",
        criteria=["Given a case, When it is filed, Then it is on time",
                  "Given a case, When it is late, Then it is flagged"],
        systems=["sys"] * n_systems, rules=["R1"], effective=effective,
    )
    s.wsjf = prioritizer.score(s, AS_OF)
    return s


def placed(p, i):
    return [s.id for s, _why in p["sprints"][i]["stories"]]


def test_capacity_is_never_exceeded():
    stories = [mk(f"S-{n:02d}", n_systems=(n % 3) + 1) for n in range(1, 8)]
    p = planner.plan(stories, capacity=8)
    assert all(sp["points"] <= 8 for sp in p["sprints"])
    placed_ids = {sid for i in range(4) for sid in placed(p, i)}
    leftover = {s.id for s in p["beyond_horizon"] + p["too_big"]} | {s.id for s, _ in p["at_risk"]}
    assert placed_ids | leftover == {s.id for s in stories}


def test_highest_wsjf_goes_first_without_deadlines():
    big = mk("S-01", kind="timely_filing", n_systems=2, denied=True)   # (13+3+8)/3 = 8.0
    mid = mk("S-02", kind="modifier", n_systems=2)                     # (8+3+3)/3  = 4.67
    low = mk("S-03", kind="reporting", n_systems=2)                    # (2+3+3)/3  = 2.67
    p = planner.plan([low, mid, big], capacity=6, n_sprints=1)
    assert placed(p, 0) == ["S-01", "S-02"]
    assert [s.id for s in p["beyond_horizon"]] == ["S-03"]


def test_deadline_story_jumps_the_queue():
    big_no_deadline = mk("S-01", kind="timely_filing", n_systems=3, denied=True)  # size 5, WSJF 4.8
    urgent_small = mk("S-02", kind="reporting", n_systems=3, effective="2027-01-29")  # size 5, WSJF 3.6
    p = planner.plan([big_no_deadline, urgent_small], capacity=5, n_sprints=2)
    assert placed(p, 0) == ["S-02"]
    assert p["sprints"][0]["stories"][0][1] == "deadline: effective 2027-01-29"
    assert placed(p, 1) == ["S-01"]


def test_effective_date_before_first_sprint_end_is_at_risk():
    s = mk("S-01", effective="2027-01-20")  # first sprint ends 2027-01-29
    p = planner.plan([s], capacity=8)
    assert placed(p, 0) == []
    assert [x.id for x, _ in p["at_risk"]] == ["S-01"]
    assert "2027-01-20" in p["at_risk"][0][1]


def test_full_deadline_window_pushes_the_weaker_story_to_at_risk():
    strong = mk("S-01", kind="timely_filing", n_systems=3, effective="2027-01-29", denied=True)
    weak = mk("S-02", kind="reporting", n_systems=3, effective="2027-01-29")
    p = planner.plan([weak, strong], capacity=5, n_sprints=2)
    assert placed(p, 0) == ["S-01"]
    assert [x.id for x, _ in p["at_risk"]] == ["S-02"]
    assert "full" in p["at_risk"][0][1]


def test_too_big_for_one_sprint_is_called_out():
    s = mk("S-01", n_systems=3)  # job size 5
    p = planner.plan([s], capacity=3)
    assert [x.id for x in p["too_big"]] == ["S-01"]
    assert placed(p, 0) == []


def test_effective_date_beyond_the_horizon_is_not_deadline_urgent():
    # every sprint in the plan ends before 2027-07-01, so the deadline cannot bind
    far = mk("S-01", n_systems=1, effective="2027-07-01")
    other = mk("S-02", n_systems=1)
    p = planner.plan([far, other], capacity=2, n_sprints=1)  # one fits, one does not
    assert p["at_risk"] == []
    assert len(p["beyond_horizon"]) == 1
    far_big = mk("S-03", n_systems=3, effective="2027-07-01")
    p = planner.plan([far_big], capacity=2, n_sprints=4)
    assert p["at_risk"] == [] and [x.id for x in p["too_big"]] == ["S-03"]


def test_start_defaults_to_the_scoring_date():
    p = planner.plan([mk("S-01")])
    assert p["start"] == AS_OF
    assert p["sprints"][0]["start"] == "2027-01-15" and p["sprints"][0]["end"] == "2027-01-29"


def test_empty_plan_and_bad_arguments():
    p = planner.plan([], capacity=8)
    assert sum(len(sp["stories"]) for sp in p["sprints"]) == 0
    assert "empty" in planner.render_text(p)
    with pytest.raises(ValueError, match="capacity"):
        planner.plan([mk("S-01")], capacity=0)
    with pytest.raises(ValueError, match="sprint length"):
        planner.plan([mk("S-01")], sprint_weeks=0)


def test_render_text_names_every_bucket():
    stories = [mk("S-01", kind="timely_filing", n_systems=3, effective="2027-01-29", denied=True),
               mk("S-02", kind="reporting", n_systems=3, effective="2027-01-29"),
               mk("S-03", n_systems=3),
               mk("S-04", n_systems=2)]
    p = planner.plan(stories, capacity=5, n_sprints=1)
    text = planner.render_text(p, preview=True)
    assert "preview" in text and "Sprint 1" in text
    assert "AT RISK" in text and "TOO BIG" not in text  # size 5 fits capacity 5
    assert "BEYOND THE PLANNING HORIZON" in text
    p2 = planner.plan(stories, capacity=3, n_sprints=1)
    assert "TOO BIG" in planner.render_text(p2)


def _cli_run(tmp_path, capsys):
    out = str(tmp_path / "out")
    assert cli.main(["--out", out, "run"]) == 0
    capsys.readouterr()  # drain the run output so later asserts see only the command under test
    return out


def test_cli_plan_needs_run_first(tmp_path, capsys):
    assert cli.main(["--out", str(tmp_path / "none"), "plan"]) == 2
    assert "run" in capsys.readouterr().err


def test_cli_plan_with_nothing_accepted_suggests_preview(tmp_path, capsys):
    out = _cli_run(tmp_path, capsys)
    assert cli.main(["--out", out, "plan"]) == 0
    assert "No accepted stories" in capsys.readouterr().out


def test_cli_plan_preview_covers_the_proposals(tmp_path, capsys):
    out = _cli_run(tmp_path, capsys)
    assert cli.main(["--out", out, "plan", "--include-awaiting"]) == 0
    text = capsys.readouterr().out
    assert "preview" in text and "Sprint 1" in text and "S-01" in text
    assert "deadline: effective" in text  # the 2027-02-15 memo cannot wait


def test_cli_plan_on_accepted_stories_and_export(tmp_path, capsys):
    out = _cli_run(tmp_path, capsys)
    assert cli.main(["--out", out, "approve", "S-01", "S-02", "--reviewer", "Vinitha"]) == 0
    capsys.readouterr()
    assert cli.main(["--out", out, "plan"]) == 0
    text = capsys.readouterr().out
    assert "accepted stories only" in text and "S-01" in text and "S-03" not in text
    assert cli.main(["--out", out, "export"]) == 0
    md = (tmp_path / "out" / "sprint_plan.md").read_text()
    assert "# Sprint plan" in md and "Sprint 1" in md and "S-01" in md


def test_cli_plan_rejects_bad_capacity(tmp_path, capsys):
    out = _cli_run(tmp_path, capsys)
    assert cli.main(["--out", out, "plan", "--capacity", "0", "--include-awaiting"]) == 2
    assert "capacity" in capsys.readouterr().err


def test_plan_md_with_nothing_accepted(tmp_path):
    result, st = _fresh(tmp_path)
    assert "No accepted stories yet" in render.plan_md(st)


def _fresh(tmp_path):
    from policypilot import gate, pipeline
    result = pipeline.run()
    return result, gate.ReviewState(result.stories, result.memos_by_id)


def test_site_plan_section_is_escaped(tmp_path):
    result, st = _fresh(tmp_path)
    from policypilot import evalrun
    st.stories["S-01"].title = "<script>alert()</script>"
    page = render.site_html(st, result, evalrun.evaluate(result))
    assert "Sprint plan (preview)" in page
    assert "<script>alert" not in page and "&lt;script&gt;" in page


def test_cli_plan_and_export_use_report_date_without_rescoring(tmp_path, capsys):
    out = _cli_run(tmp_path, capsys)
    assert cli.main(["--out", out, "approve", "S-07", "--reviewer", "Vinitha"]) == 0
    capsys.readouterr()
    path = Path(out) / "review_state.json"
    saved = path.read_bytes()
    for as_of, at_risk in [("2027-02-01", False), ("2027-02-02", True)]:
        args = ["--out", out, "--as-of", as_of]
        assert cli.main(args + ["plan"]) == 0
        text = capsys.readouterr().out
        assert f"starting {as_of}" in text
        assert ("AT RISK" in text) == at_risk
        assert cli.main(args + ["export"]) == 0
        capsys.readouterr()
        exported = (Path(out) / "sprint_plan.md").read_text()
        digest = (Path(out) / "digest.md").read_text()
        assert f"starting {as_of}" in exported
        assert ("## At risk" in exported) == at_risk
        assert ("## Sprint risk" in digest) == at_risk
    assert path.read_bytes() == saved


def test_cli_plan_preview_uses_report_date(tmp_path, capsys):
    out = _cli_run(tmp_path, capsys)
    assert cli.main(["--out", out, "--as-of", "2027-02-02", "plan", "--include-awaiting"]) == 0
    text = capsys.readouterr().out
    assert "preview" in text and "starting 2027-02-02" in text
