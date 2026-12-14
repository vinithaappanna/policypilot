import pytest

from policypilot import cli, gate, planner, render

from test_digest import mk, state_of, cli_run


def sprint_of(p, sid):
    for sp in p["sprints"]:
        for s, _why in sp["stories"]:
            if s.id == sid:
                return sp["index"]
    return None


def test_depends_links_and_logs():
    st = state_of(mk("S-01"), mk("S-02"))
    st.depends("S-01", "V", ["S-02"])
    assert st.stories["S-01"].depends_on == ["S-02"]
    entry = st.log[-1]
    assert entry["action"] == "depends" and entry["reviewer"] == "V"
    assert entry["detail"] == "needs S-02"
    st.depends("S-01", "V", ["S-02"])  # a repeat link is a no-op, still logged
    assert st.stories["S-01"].depends_on == ["S-02"]
    assert "already depended" in st.log[-1]["detail"]


def test_depends_rejects_self_unknown_declined_and_cycles():
    st = state_of(mk("S-01"), mk("S-02"), mk("S-03"), mk("S-04"))
    st.reject("S-03", "V", "later quarter")
    with pytest.raises(gate.GateError, match="itself"):
        st.depends("S-01", "V", ["S-01"])
    with pytest.raises(gate.GateError, match="unknown story"):
        st.depends("S-01", "V", ["S-99"])
    with pytest.raises(gate.GateError, match="declined"):
        st.depends("S-01", "V", ["S-03"])
    st.depends("S-01", "V", ["S-02"])
    st.depends("S-02", "V", ["S-04"])
    with pytest.raises(gate.GateError, match="cycle"):
        st.depends("S-04", "V", ["S-01"])  # S-04 -> S-01 -> S-02 -> S-04
    with pytest.raises(gate.GateError, match="reviewer"):
        st.depends("S-01", "", ["S-02"])
    with pytest.raises(gate.GateError, match="no dependencies"):
        st.depends("S-01", "V", [])


def test_depends_refuses_decided_stories():
    st = state_of(mk("S-01"), mk("S-02"))
    st.approve("S-01", "V")
    with pytest.raises(gate.GateError, match="already approved"):
        st.depends("S-01", "V", ["S-02"])
    with pytest.raises(gate.GateError, match="already approved"):
        st.undepend("S-01", "V", ["S-02"])


def test_undepend_drops_links_and_validates():
    st = state_of(mk("S-01"), mk("S-02"), mk("S-03"))
    st.depends("S-01", "V", ["S-02", "S-03"])
    st.undepend("S-01", "V", ["S-02"])
    assert st.stories["S-01"].depends_on == ["S-03"]
    assert st.log[-1]["action"] == "undepend"
    with pytest.raises(gate.GateError, match="does not depend on"):
        st.undepend("S-01", "V", ["S-02"])


def test_planner_schedules_dependencies_first():
    # S-01 outranks S-02 but needs it; S-02 must land in an earlier sprint.
    a, b = mk("S-01"), mk("S-02")
    a.wsjf["score"], b.wsjf["score"] = 9.0, 1.0
    a.wsjf["job_size"] = b.wsjf["job_size"] = 2
    a.depends_on = ["S-02"]
    p = planner.plan([a, b], capacity=8, start="2027-01-15")
    assert sprint_of(p, "S-02") < sprint_of(p, "S-01")
    assert p["blocked"] == []


def test_planner_blocks_stories_whose_dependencies_are_missing():
    a = mk("S-01")
    a.depends_on = ["S-09"]
    p = planner.plan([a], capacity=8, start="2027-01-15")
    assert [s.id for s, _ in p["blocked"]] == ["S-01"]
    assert "S-09" in p["blocked"][0][1]
    assert sprint_of(p, "S-01") is None


def test_planner_blocks_stories_whose_dependencies_never_scheduled():
    dep = mk("S-02")
    dep.wsjf["job_size"] = 99  # too big for one sprint
    a = mk("S-01")
    a.wsjf["job_size"] = 2
    a.depends_on = ["S-02"]
    p = planner.plan([a, dep], capacity=8, start="2027-01-15")
    assert [s.id for s in p["too_big"]] == ["S-02"]
    assert [s.id for s, _ in p["blocked"]] == ["S-01"]
    assert "not scheduled" in p["blocked"][0][1]


def test_planner_never_schedules_a_dependent_past_its_deadline():
    # S-01 fills the only sprint that ends before S-02's memo takes effect.
    # S-02 must be called out at risk, not silently scheduled to finish late.
    dep = mk("S-01")
    dep.wsjf["score"], dep.wsjf["job_size"] = 9.0, 5
    a = mk("S-02", effective="2027-01-29")  # only sprint 1 (ends 2027-01-29) is on time
    a.wsjf["job_size"] = 5
    a.depends_on = ["S-01"]
    p = planner.plan([dep, a], capacity=5, start="2027-01-15")
    assert sprint_of(p, "S-01") == 0
    assert sprint_of(p, "S-02") is None
    assert [s.id for s, _ in p["at_risk"]] == ["S-02"]
    assert "S-01" in p["at_risk"][0][1] and "did not finish early enough" in p["at_risk"][0][1]
    assert "2027-01-29" in p["at_risk"][0][1]


def test_planner_schedules_a_dependent_on_time_when_its_dependency_finishes_early():
    dep = mk("S-01")
    dep.wsjf["score"], dep.wsjf["job_size"] = 9.0, 2
    a = mk("S-02", effective="2027-02-12")  # sprint 2 is the last on-time sprint
    a.wsjf["job_size"] = 2
    a.depends_on = ["S-01"]
    p = planner.plan([dep, a], capacity=5, start="2027-01-15")
    assert sprint_of(p, "S-01") == 0
    assert sprint_of(p, "S-02") == 1
    assert p["sprints"][1]["stories"][0][1] == "deadline: effective 2027-02-12"
    assert p["at_risk"] == []


def test_planner_text_shows_the_blocked_bucket():
    a = mk("S-01")
    a.depends_on = ["S-09"]
    text = planner.render_text(planner.plan([a], capacity=8, start="2027-01-15"))
    assert "BLOCKED BY DEPENDENCIES" in text and "S-09" in text


def test_card_shows_dependencies():
    s = mk("S-01")
    assert "Depends on:" not in render.story_card(s, "proposed")
    s.depends_on = ["S-02", "S-03"]
    card = render.story_card(s, "proposed")
    assert "Depends on: S-02, S-03" in card


def test_dependencies_survive_save_and_load(tmp_path):
    st = state_of(mk("S-01"), mk("S-02"))
    st.depends("S-01", "V", ["S-02"])
    st.save(tmp_path / "state.json")
    back = gate.ReviewState.load(tmp_path / "state.json", {})
    assert back.stories["S-01"].depends_on == ["S-02"]
    assert back.log[-1]["action"] == "depends"


def test_cli_depends_round_trip(tmp_path, capsys):
    out = cli_run(tmp_path)
    rc = cli.main(["--out", out, "depends", "S-12", "--reviewer", "V", "--needs", "S-05"])
    assert rc == 0
    assert "S-12 depends on: S-05" in capsys.readouterr().out
    assert cli.main(["--out", out, "show", "S-12"]) == 0
    assert "Depends on: S-05" in capsys.readouterr().out
    rc = cli.main(["--out", out, "depends", "S-12", "--reviewer", "V", "--drop", "S-05"])
    assert rc == 0
    assert "S-12 depends on: nothing" in capsys.readouterr().out


def test_cli_depends_needs_a_direction_and_a_clean_edge(tmp_path, capsys):
    out = cli_run(tmp_path)
    rc = cli.main(["--out", out, "depends", "S-12", "--reviewer", "V"])
    assert rc == 2
    assert "--needs" in capsys.readouterr().err
    rc = cli.main(["--out", out, "depends", "S-05", "--reviewer", "V", "--needs", "S-05"])
    assert rc == 2
    assert "itself" in capsys.readouterr().err
