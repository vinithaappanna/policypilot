"""Taking back an approval."""
import json

import pytest

from policypilot import cli, digest, gate, planner

from test_digest import AS_OF, cli_run, mk, state_of


def test_withdraw_returns_an_approved_story_to_review_and_logs_why():
    st = state_of(mk("S-01"))
    st.approve("S-01", "V")
    assert st.withdraw("S-01", " W ", " approved the wrong row ") == []
    assert st.status["S-01"] == "proposed" and st.groups()["accepted"] == []
    entry = st.log[-1]
    assert (entry["action"], entry["reviewer"], entry["detail"]) == ("withdraw", "W", "approved the wrong row")
    assert [e["action"] for e in st.log] == ["approve", "withdraw"]  # history is kept
    st.approve("S-01", "W")


@pytest.mark.parametrize("sid, reviewer, reason, message", [
    ("S-01", "", "why", "reviewer"),
    ("S-01", "V", "  ", "reason"),
    ("S-02", "V", "why", "only approved"),
    ("S-03", "V", "why", "only approved"),
    ("S-99", "V", "why", "unknown story"),
])
def test_withdraw_refusals_change_nothing(sid, reviewer, reason, message):
    st = state_of(mk("S-01"), mk("S-02"), mk("S-03"))
    st.approve("S-01", "V")
    st.reject("S-03", "V", "later")
    status, entries = dict(st.status), len(st.log)
    with pytest.raises(gate.GateError, match=message):
        st.withdraw(sid, reviewer, reason)
    assert st.status == status and len(st.log) == entries


def test_approved_dependents_are_named_and_blocked_in_the_plan():
    st = state_of(mk("S-01"), mk("S-02"), mk("S-03"))
    st.depends("S-02", "V", ["S-01"])
    st.depends("S-03", "V", ["S-01"])
    st.approve("S-01", "V")
    st.approve("S-02", "V")
    assert st.withdraw("S-01", "V", "payer paused the rule") == ["S-02"]
    assert st.status["S-02"] == "approved"
    plan = planner.plan(st.groups()["accepted"], start=AS_OF)
    assert [s.id for s, _why in plan["blocked"]] == ["S-02"]


def test_withdrawn_override_leaves_the_verify_list():
    st = state_of(mk("S-01"))
    st.edit("S-01", "V", "want", "the checker to flag visits older than 999 hours")
    st.approve("S-01", "V", override_reason="payer confirmed")
    assert [s.id for s in digest.build(st, AS_OF)["overridden"]] == ["S-01"]
    st.withdraw("S-01", "V", "the payer did not confirm it")
    report = digest.build(st, AS_OF)
    assert report["overridden"] == [] and [s.id for s in report["blocked"]] == ["S-01"]


def test_verify_list_ignores_override_entries_under_retired_ids():
    st = state_of(mk("S-01"))
    st.log.append({"seq": 1, "at": "x", "action": "approve", "story": "S-40",
                   "reviewer": "V", "detail": "critic override: old"})
    assert digest.build(st, AS_OF)["overridden"] == []


def test_withdraw_from_the_command_line_persists(tmp_path, capsys):
    out = cli_run(tmp_path)
    assert cli.main(["--out", out, "approve", "S-01", "--reviewer", "V"]) == 0
    capsys.readouterr()
    args = ["--out", out, "withdraw", "S-01", "--reviewer", "V", "--reason", "mistake"]
    assert cli.main(args) == 0
    assert "withdrew approval of S-01" in capsys.readouterr().out
    saved = json.loads((tmp_path / "out" / "review_state.json").read_text(encoding="utf-8"))
    assert saved["status"]["S-01"] == "proposed" and saved["log"][-1]["action"] == "withdraw"
    assert cli.main(args) == 2
    assert "only approved" in capsys.readouterr().err
