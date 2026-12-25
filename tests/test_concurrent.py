"""Reviewers acting at the same moment must not lose each other's decisions."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from policypilot import cli, files

from test_digest import cli_run

ROOT = Path(__file__).resolve().parents[1]


def start(out, *args):
    return subprocess.Popen([sys.executable, "-m", "policypilot", "--out", out, *args],
                            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def saved(out):
    return json.loads((Path(out) / "review_state.json").read_text(encoding="utf-8"))


def test_simultaneous_approvals_are_all_kept(tmp_path):
    out = cli_run(tmp_path)
    ids = [f"S-{n:02d}" for n in range(1, 13)]
    running = [start(out, "approve", sid, "--reviewer", "V") for sid in ids]
    for process in running:
        _out, err = process.communicate(timeout=60)
        assert process.returncode == 0, err
    state = saved(out)
    assert all(state["status"][sid] == "approved" for sid in ids)
    assert sorted(e["story"] for e in state["log"]) == ids
    assert [e["seq"] for e in state["log"]] == list(range(1, 13))


def test_an_update_waits_for_the_one_holding_the_state(tmp_path):
    out = cli_run(tmp_path)
    with files.locked(Path(out) / "review_state.json"):
        process = start(out, "comment", "S-01", "--reviewer", "V", "--text", "queued")
        with pytest.raises(subprocess.TimeoutExpired):
            process.wait(timeout=1.5)
        assert saved(out)["log"] == []
    process.communicate(timeout=60)
    assert process.returncode == 0 and saved(out)["log"][0]["detail"] == "queued"


def test_a_failed_update_releases_the_lock(tmp_path):
    out = cli_run(tmp_path)
    assert cli.main(["--out", out, "approve", "S-99", "--reviewer", "V"]) == 2
    assert start(out, "approve", "S-01", "--reviewer", "V").wait(timeout=60) == 0


def test_updating_a_missing_review_creates_nothing(tmp_path):
    out = tmp_path / "nowhere"
    assert cli.main(["--out", str(out), "approve", "S-01", "--reviewer", "V"]) == 2
    assert not out.exists()


def test_multiline_comments_stay_on_one_log_row(tmp_path, capsys):
    out = cli_run(tmp_path)
    assert cli.main(["--out", out, "comment", "S-01", "--reviewer", "V", "--text", "first\nsecond"]) == 0
    assert cli.main(["--out", out, "export"]) == 0
    row = (Path(out) / "decision_log.md").read_text(encoding="utf-8").strip().splitlines()[-1]
    assert "first second |" in row
    capsys.readouterr()
    assert cli.main(["--out", out, "log"]) == 0
    assert len(capsys.readouterr().out.strip().splitlines()) == 1
