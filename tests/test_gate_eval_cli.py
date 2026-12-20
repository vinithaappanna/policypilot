import json

import pytest

from policypilot import cli, evalrun, gate, pipeline, render


def fresh(clock=lambda: "2027-01-15T00:00:00+00:00"):
    result = pipeline.run()
    return result, gate.ReviewState(result.stories, result.memos_by_id, clock)


def test_nothing_is_accepted_by_default():
    _, st = fresh()
    g = st.groups()
    assert g["accepted"] == [] and len(g["awaiting"]) == 20
    assert "No decisions recorded" in render.log_md(st)


def test_approve_needs_a_named_reviewer_and_is_logged():
    _, st = fresh()
    with pytest.raises(gate.GateError, match="named reviewer"):
        st.approve("S-01", "  ")
    st.approve("S-01", "Vinitha")
    assert st.status["S-01"] == "approved"
    assert st.log[0]["reviewer"] == "Vinitha" and st.log[0]["action"] == "approve"
    with pytest.raises(gate.GateError, match="already approved"):
        st.approve("S-01", "Vinitha")
    with pytest.raises(gate.GateError, match="unknown story"):
        st.approve("S-99", "Vinitha")


def test_reject_requires_a_reason():
    _, st = fresh()
    with pytest.raises(gate.GateError, match="reason"):
        st.reject("S-02", "V", " ")
    st.reject("S-02", "V", "out of scope for Q1")
    assert st.status["S-02"] == "declined"
    assert st.log[-1]["detail"] == "out of scope for Q1"


def test_edit_is_rechecked_and_a_bad_edit_blocks_approval():
    _, st = fresh()
    st.edit("S-03", "V", "want", "the checker to flag visits older than 999 hours")
    assert st.stories["S-03"].critic["verdict"] == "reject"
    assert any("invented-number" in r for r in st.stories["S-03"].critic["reasons"])
    with pytest.raises(gate.GateError, match="override reason"):
        st.approve("S-03", "V")
    assert st.groups()["blocked"][0].id == "S-03"
    st.approve("S-03", "V", override_reason="number confirmed with payer by phone")
    assert "critic override" in st.log[-1]["detail"]
    with pytest.raises(gate.GateError, match="only title"):
        st.edit("S-04", "V", "quote", "x")


def test_state_round_trip(tmp_path):
    result, st = fresh()
    st.approve("S-01", "V")
    st.edit("S-05", "V", "title", "Better title")
    st.save(tmp_path / "s.json")
    back = gate.ReviewState.load(tmp_path / "s.json", result.memos_by_id)
    assert back.status["S-01"] == "approved"
    assert back.stories["S-05"].title == "Better title"
    assert back.log == st.log


def test_load_errors_are_plain(tmp_path):
    result, _ = fresh()
    with pytest.raises(gate.GateError, match="run"):
        gate.ReviewState.load(tmp_path / "none.json", result.memos_by_id)
    (tmp_path / "bad.json").write_text("{not json")
    with pytest.raises(gate.GateError, match="unreadable"):
        gate.ReviewState.load(tmp_path / "bad.json", result.memos_by_id)


def test_eval_meets_gates_on_the_shipped_memos():
    result, _ = fresh()
    report = evalrun.evaluate(result)
    assert report["passed"], report["failures"]
    assert report["counts"]["mutants"] == 20 * 6
    assert report["missed"] == [] and report["extra"] == []


def test_eval_fails_when_the_gold_expects_something_missing(tmp_path):
    result, _ = fresh()
    gold = json.loads(evalrun.DEFAULT_GOLD.read_text())
    gold["obligations"]["REP-2027-08"].append("S3")
    p = tmp_path / "g.json"
    p.write_text(json.dumps(gold))
    report = evalrun.evaluate(result, p)
    assert ("REP-2027-08", "S3") in report["missed"]


def test_eval_fails_when_the_guard_is_blind():
    result, _ = fresh()
    result.quarantined = []
    report = evalrun.evaluate(result)
    assert "injection_recall" in report["failures"] and not report["passed"]


def test_trace_csv_has_one_row_per_story():
    _, st = fresh()
    lines = render.trace_csv(st).strip().splitlines()
    assert len(lines) == 21 and lines[0].startswith("memo,sentence,quote")


def test_html_escapes_memo_text():
    result, st = fresh()
    st.stories["S-01"].quote = "<script>alert(1)</script>"
    page = render.site_html(st, result, evalrun.evaluate(result))
    assert "<script>alert" not in page and "&lt;script&gt;" in page


def test_checked_in_site_is_up_to_date():
    from pathlib import Path
    result, st = fresh()
    page = render.site_html(st, result, evalrun.evaluate(result))
    assert (Path(__file__).resolve().parent.parent / "docs" / "index.html").read_text() == page


def test_cli_flow_run_approve_export(tmp_path, capsys):
    out = str(tmp_path / "out")
    assert cli.main(["--out", out, "run"]) == 0
    assert cli.main(["--out", out, "approve", "S-06", "--reviewer", "Vinitha"]) == 0
    assert cli.main(["--out", out, "reject", "S-07", "--reviewer", "Vinitha", "--reason", "later"]) == 0
    assert cli.main(["--out", out, "export"]) == 0
    md = (tmp_path / "out" / "backlog.md").read_text()
    assert "Accepted (approved by a named reviewer) (1)" in md and "Declined by a reviewer (1)" in md
    assert "Quarantined memo sentences" in md
    assert "Vinitha" in (tmp_path / "out" / "decision_log.md").read_text()


def test_cli_errors_exit_2_without_traceback(tmp_path, capsys):
    out = str(tmp_path / "o")
    assert cli.main(["--out", out, "show"]) == 2
    assert "run" in capsys.readouterr().err
    assert cli.main(["--memos", str(tmp_path), "demo"]) == 2
    assert cli.main(["--out", out, "run", "--live"]) == 2  # no API settings


def test_cli_eval_exit_code(capsys):
    assert cli.main(["eval"]) == 0


def test_cli_demo_approves_nothing(capsys):
    assert cli.main(["demo"]) == 0
    text = capsys.readouterr().out
    assert "ACCEPTED (0)" in text and "gates: PASS" in text


def test_every_command_is_documented_in_the_readme():
    from pathlib import Path
    readme = (Path(__file__).resolve().parent.parent / "README.md").read_text()
    for c in cli.COMMANDS:
        assert f"python -m policypilot {c}" in readme or f"policypilot {c}" in readme, c


def test_cli_run_preserves_existing_review_state(tmp_path, capsys):
    out = tmp_path / "out"
    args = ["--out", str(out)]
    assert cli.main(args + ["run"]) == 0
    assert cli.main(args + ["approve", "S-01", "--reviewer", "Demo Reviewer"]) == 0
    assert cli.main(args + ["comment", "S-01", "--reviewer", "Demo Reviewer", "--text", "Ready for planning"]) == 0
    path = out / "review_state.json"
    before = path.read_bytes()
    capsys.readouterr()
    assert cli.main(args + ["run"]) == 2
    err = capsys.readouterr().err
    assert "already exists" in err and "--out" in err and "refresh" in err
    assert path.read_bytes() == before
    fresh_out = tmp_path / "new-run"
    assert cli.main(["--out", str(fresh_out), "run"]) == 0
    assert (fresh_out / path.name).is_file() and path.read_bytes() == before


def test_cli_run_does_not_replace_unreadable_state(tmp_path, capsys):
    path = tmp_path / "review_state.json"
    path.write_text("incomplete state", encoding="utf-8")
    assert cli.main(["--out", str(tmp_path), "run"]) == 2
    assert "already exists" in capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == "incomplete state"


def test_cli_batch_approval_reports_nothing_saved_if_one_story_is_unknown(tmp_path, capsys):
    args = ["--out", str(tmp_path)]
    assert cli.main(args + ["run"]) == 0
    path = tmp_path / "review_state.json"
    before = path.read_bytes()
    capsys.readouterr()
    assert cli.main(args + ["approve", "S-01", "S-99", "--reviewer", "Demo Reviewer"]) == 2
    captured = capsys.readouterr()
    assert "unknown story S-99" in captured.err
    assert captured.out == ""
    assert path.read_bytes() == before
    assert cli.main(args + ["approve", "S-01", "S-02", "--reviewer", "Demo Reviewer"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "approved S-01 by Demo Reviewer", "approved S-02 by Demo Reviewer",
    ]
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert [saved["status"][sid] for sid in ("S-01", "S-02")] == ["approved", "approved"]
    assert [entry["story"] for entry in saved["log"]] == ["S-01", "S-02"]


@pytest.mark.parametrize("command", [
    ["approve", "S-01"],
    ["assign", "S-01", "--to", "Casey"],
    ["assign", "S-01", "--clear"],
])
def test_cli_does_not_confirm_review_updates_when_saving_fails(tmp_path, capsys, monkeypatch, command):
    args = ["--out", str(tmp_path)]
    assert cli.main(args + ["run"]) == 0
    assert cli.main(args + ["assign", "S-01", "--reviewer", "Demo Reviewer", "--to", "Morgan"]) == 0
    capsys.readouterr()

    def fail_to_save(self, path):
        raise OSError("simulated write failure")

    monkeypatch.setattr(gate.ReviewState, "save", fail_to_save)
    assert cli.main(args + command + ["--reviewer", "Demo Reviewer"]) == 2
    captured = capsys.readouterr()
    assert "simulated write failure" in captured.err
    assert captured.out == ""
