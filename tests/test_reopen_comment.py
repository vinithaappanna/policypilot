import pytest

from policypilot import cli, gate, render

from test_digest import mk, state_of, cli_run


def test_reopen_returns_a_declined_story_to_proposed():
    st = state_of(mk("S-01"))
    st.reject("S-01", "V", "later quarter")
    assert st.status["S-01"] == "declined"
    st.reopen("S-01", "W", "budget restored for Q3")
    assert st.status["S-01"] == "proposed"
    entry = st.log[-1]
    assert entry["action"] == "reopen" and entry["reviewer"] == "W"
    assert entry["detail"] == "budget restored for Q3"
    st.approve("S-01", "W")  # a reopened story can be decided again


def test_reopen_only_applies_to_declined():
    st = state_of(mk("S-01"), mk("S-02"))
    st.approve("S-02", "V")
    with pytest.raises(gate.GateError, match="only declined"):
        st.reopen("S-01", "V", "reason")  # still proposed
    with pytest.raises(gate.GateError, match="only declined"):
        st.reopen("S-02", "V", "reason")  # approved
    with pytest.raises(gate.GateError, match="reason"):
        st.reject("S-01", "V", "later")
        st.reopen("S-01", "V", "  ")
    with pytest.raises(gate.GateError, match="reviewer"):
        st.reopen("S-01", "", "reason")
    with pytest.raises(gate.GateError, match="unknown story"):
        st.reopen("S-99", "V", "reason")


def test_comment_records_without_changing_state():
    st = state_of(mk("S-01"), mk("S-02"))
    st.reject("S-02", "V", "later quarter")
    st.comment("S-01", "V", "payer confirmed the 90-day window by phone")
    st.comment("S-02", "W", "revisit after the Q3 planning call")
    assert st.status["S-01"] == "proposed" and st.status["S-02"] == "declined"
    remarks = [e for e in st.log if e["action"] == "comment"]
    assert len(remarks) == 2
    assert remarks[0]["story"] == "S-01" and remarks[0]["reviewer"] == "V"
    assert remarks[1]["detail"] == "revisit after the Q3 planning call"


def test_comment_needs_reviewer_text_and_a_real_story():
    st = state_of(mk("S-01"))
    with pytest.raises(gate.GateError, match="reviewer"):
        st.comment("S-01", " ", "text")
    with pytest.raises(gate.GateError, match="empty"):
        st.comment("S-01", "V", "  ")
    with pytest.raises(gate.GateError, match="unknown story"):
        st.comment("S-99", "V", "text")


def test_card_shows_only_its_own_comments():
    st = state_of(mk("S-01"), mk("S-02"))
    st.comment("S-01", "V", "window confirmed")
    st.comment("S-02", "W", "unrelated remark")
    st.comment("S-01", "W", "second look: still right")
    card = render.story_card(st.stories["S-01"], st.status["S-01"], st.log)
    assert "Reviewer comments:" in card
    assert "V: window confirmed" in card and "W: second look: still right" in card
    assert "unrelated remark" not in card
    # a story with no comments and no log passed stays clean
    plain = render.story_card(st.stories["S-02"], st.status["S-02"])
    assert "Reviewer comments:" not in plain


def test_reopen_and_comment_survive_save_and_load(tmp_path):
    st = state_of(mk("S-01"))
    st.reject("S-01", "V", "later quarter")
    st.comment("S-01", "V", "payer call scheduled")
    st.reopen("S-01", "W", "budget restored")
    st.save(tmp_path / "state.json")
    back = gate.ReviewState.load(tmp_path / "state.json", {})
    assert back.status["S-01"] == "proposed"
    actions = [e["action"] for e in back.log]
    assert actions == ["reject", "comment", "reopen"]


def test_cli_reopen_and_comment_round_trip(tmp_path, capsys):
    out = cli_run(tmp_path)
    assert cli.main(["--out", out, "reject", "S-07", "--reviewer", "V",
                     "--reason", "later quarter"]) == 0
    assert cli.main(["--out", out, "comment", "S-07", "--reviewer", "V",
                     "--text", "payer confirmed the window by phone"]) == 0
    assert "comment recorded on S-07" in capsys.readouterr().out
    assert cli.main(["--out", out, "show", "S-07"]) == 0
    text = capsys.readouterr().out
    assert "[declined]" in text and "V: payer confirmed the window by phone" in text
    assert cli.main(["--out", out, "reopen", "S-07", "--reviewer", "V",
                     "--reason", "budget restored for Q3"]) == 0
    assert "reopened S-07" in capsys.readouterr().out
    assert cli.main(["--out", out, "show", "S-07"]) == 0
    assert "[proposed]" in capsys.readouterr().out


def test_cli_reopen_rejects_non_declined(tmp_path, capsys):
    out = cli_run(tmp_path)
    rc = cli.main(["--out", out, "reopen", "S-03", "--reviewer", "V", "--reason", "r"])
    assert rc == 2
    assert "only declined" in capsys.readouterr().err
