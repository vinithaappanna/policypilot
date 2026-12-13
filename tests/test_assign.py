import pytest

from policypilot import cli, digest, gate, render

from test_digest import AS_OF, mk, state_of, cli_run


def test_assign_routes_and_logs():
    st = state_of(mk("S-01"))
    st.assign("S-01", "V", " Priya ")
    assert st.stories["S-01"].assignee == "Priya"
    entry = st.log[-1]
    assert entry["action"] == "assign" and entry["reviewer"] == "V"
    assert entry["detail"] == "-> Priya"


def test_assign_validates_everything():
    st = state_of(mk("S-01"), mk("S-02"))
    st.approve("S-02", "V")
    with pytest.raises(gate.GateError, match="already approved"):
        st.assign("S-02", "V", "Priya")
    with pytest.raises(gate.GateError, match="assignee"):
        st.assign("S-01", "V", "  ")
    with pytest.raises(gate.GateError, match="reviewer"):
        st.assign("S-01", "", "Priya")
    with pytest.raises(gate.GateError, match="unknown story"):
        st.assign("S-99", "V", "Priya")


def test_unassign_clears_and_validates():
    st = state_of(mk("S-01"))
    with pytest.raises(gate.GateError, match="not assigned"):
        st.unassign("S-01", "V")
    st.assign("S-01", "V", "Priya")
    st.unassign("S-01", "W")
    assert st.stories["S-01"].assignee is None
    entry = st.log[-1]
    assert entry["action"] == "unassign" and entry["detail"] == "was Priya"


def test_card_shows_the_assignee_only_when_set():
    s = mk("S-01")
    assert "Assigned to:" not in render.story_card(s, "proposed")
    s.assignee = "Priya"
    assert "Assigned to: Priya" in render.story_card(s, "proposed")


def test_digest_groups_proposed_work_by_owner():
    a, b, c, d = mk("S-01"), mk("S-02"), mk("S-03"), mk("S-04")
    st = state_of(a, b, c, d)
    st.assign("S-03", "V", "Priya")
    st.assign("S-01", "V", "Priya")
    st.assign("S-02", "V", "Ravi")
    st.approve("S-04", "V")  # decided stories keep out of the queue
    r = digest.build(st, AS_OF)
    assert [(n, [s.id for s in v]) for n, v in r["assignments"]] == [
        ("Priya", ["S-01", "S-03"]), ("Ravi", ["S-02"]),
    ]
    text = digest.render_text(r)
    assert "ASSIGNED (3)" in text and "Priya: S-01, S-03" in text and "Ravi: S-02" in text


def test_assignment_survives_save_and_load(tmp_path):
    st = state_of(mk("S-01"))
    st.assign("S-01", "V", "Priya")
    st.save(tmp_path / "state.json")
    back = gate.ReviewState.load(tmp_path / "state.json", {})
    assert back.stories["S-01"].assignee == "Priya"
    assert back.log[-1]["action"] == "assign"


def test_cli_assign_round_trip(tmp_path, capsys):
    out = cli_run(tmp_path)
    assert cli.main(["--out", out, "assign", "S-03", "--reviewer", "V", "--to", "Priya"]) == 0
    assert "assigned S-03 to Priya" in capsys.readouterr().out
    assert cli.main(["--out", out, "show", "S-03"]) == 0
    assert "Assigned to: Priya" in capsys.readouterr().out
    assert cli.main(["--out", out, "digest"]) == 0
    assert "Priya: S-03" in capsys.readouterr().out
    assert cli.main(["--out", out, "assign", "S-03", "--reviewer", "V", "--clear"]) == 0
    assert "S-03 is unassigned" in capsys.readouterr().out
    assert cli.main(["--out", out, "show", "S-03"]) == 0
    assert "Assigned to:" not in capsys.readouterr().out


def test_cli_assign_rejects_decided_and_double_clear(tmp_path, capsys):
    out = cli_run(tmp_path)
    assert cli.main(["--out", out, "approve", "S-03", "--reviewer", "V"]) == 0
    rc = cli.main(["--out", out, "assign", "S-03", "--reviewer", "V", "--to", "Priya"])
    assert rc == 2
    assert "already approved" in capsys.readouterr().err
    rc = cli.main(["--out", out, "assign", "S-05", "--reviewer", "V", "--clear"])
    assert rc == 2
    assert "not assigned" in capsys.readouterr().err
