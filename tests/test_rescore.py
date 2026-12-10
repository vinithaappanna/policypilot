from pathlib import Path

import pytest

from policypilot import cli, gate, render

from test_digest import mk, state_of, cli_run


def test_rescore_recomputes_and_reranks():
    st = state_of(mk("S-01"), mk("S-02"), mk("S-03"))
    old = st.stories["S-03"].wsjf["score"]
    st.rescore("S-03", "V", {"business_value": 13, "time_criticality": 13,
                             "risk_reduction": 13, "job_size": 1}, "deadline moved up")
    w = st.stories["S-03"].wsjf
    assert w["score"] == 39.0 and w["score"] != old
    assert st.order[0] == "S-03"  # highest score now leads the backlog
    entry = st.log[-1]
    assert entry["action"] == "rescore" and entry["reviewer"] == "V"
    assert "reason: deadline moved up" in entry["detail"]
    assert "business_value" in entry["detail"] and "->" in entry["detail"]


def test_rescore_returns_the_values_it_replaced():
    st = state_of(mk("S-01"))
    before = dict(st.stories["S-01"].wsjf)
    old = st.rescore("S-01", "V", {"job_size": 2}, "smaller than scored")
    assert old["job_size"] == before["job_size"]
    assert st.stories["S-01"].wsjf["job_size"] == 2
    # untouched inputs survive
    assert st.stories["S-01"].wsjf["business_value"] == before["business_value"]


@pytest.mark.parametrize("inputs", [{}, {"velocity": 5}])
def test_rescore_rejects_missing_or_unknown_inputs(inputs):
    st = state_of(mk("S-01"))
    with pytest.raises(gate.GateError):
        st.rescore("S-01", "V", inputs, "reason")


@pytest.mark.parametrize("value", [0, 14, True, "5", 2.5])
def test_rescore_rejects_out_of_scale_values(value):
    st = state_of(mk("S-01"))
    with pytest.raises(gate.GateError, match="1 to 13"):
        st.rescore("S-01", "V", {"job_size": value}, "reason")


def test_rescore_needs_reviewer_and_reason():
    st = state_of(mk("S-01"))
    with pytest.raises(gate.GateError, match="reviewer"):
        st.rescore("S-01", "", {"job_size": 2}, "reason")
    with pytest.raises(gate.GateError, match="reason"):
        st.rescore("S-01", "V", {"job_size": 2}, "  ")
    with pytest.raises(gate.GateError, match="unknown story"):
        st.rescore("S-99", "V", {"job_size": 2}, "reason")


def test_rescore_refuses_decided_stories():
    st = state_of(mk("S-01"))
    st.approve("S-01", "V")
    with pytest.raises(gate.GateError, match="already approved"):
        st.rescore("S-01", "V", {"job_size": 2}, "reason")


def test_rescore_survives_save_and_load(tmp_path):
    st = state_of(mk("S-01"), mk("S-02"))
    st.rescore("S-02", "V", {"time_criticality": 12}, "deadline moved up")
    st.save(tmp_path / "state.json")
    back = gate.ReviewState.load(tmp_path / "state.json", {})
    assert back.stories["S-02"].wsjf["time_criticality"] == 12
    assert back.log[-1]["action"] == "rescore"
    assert back.order[0] == st.order[0]


def test_story_card_shows_everything_a_reviewer_needs():
    s = mk("S-01", effective="2027-02-01")
    card = render.story_card(s, "proposed")
    assert "S-01" in card and "[proposed]" in card and s.title in card
    assert "As a appeals analyst, I want w" in card and "so that b." in card
    assert card.count("\n    - ") == 2  # both acceptance criteria
    assert "M-1#S1" in card and "Appeals must be filed within 60 days." in card
    assert "Systems: sys" in card and "rules: R1" in card and "effective 2027-02-01" in card
    w = s.wsjf
    assert f"WSJF {w['score']} = (value {w['business_value']}" in card
    assert f"/ size {w['job_size']}" in card
    assert "Critic: pass" in card


def test_cli_rescore_and_show_cards(tmp_path, capsys):
    out = cli_run(tmp_path)
    rc = cli.main(["--out", out, "rescore", "S-03", "--reviewer", "V",
                   "--set", "time-criticality=11", "--reason", "deadline moved up"])
    assert rc == 0
    assert "rescored S-03: WSJF" in capsys.readouterr().out
    assert cli.main(["--out", out, "show", "S-03"]) == 0
    text = capsys.readouterr().out
    assert "S-03  [proposed]" in text and "WSJF" in text and "time 11" in text
    assert cli.main(["--out", out, "show"]) == 0  # no ids still prints the groups
    assert "AWAITING REVIEW" in capsys.readouterr().out


def test_cli_rescore_rejects_bad_set_and_unknown_id(tmp_path, capsys):
    out = cli_run(tmp_path)
    rc = cli.main(["--out", out, "rescore", "S-03", "--reviewer", "V",
                   "--set", "job-size=big", "--reason", "r"])
    assert rc == 2
    assert "INPUT=VALUE" in capsys.readouterr().err
    rc = cli.main(["--out", out, "show", "S-99"])
    assert rc == 2
    assert "unknown story S-99" in capsys.readouterr().err
