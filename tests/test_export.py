"""Exported files must be safe to open and honest about their dates."""
import csv
import io
import json
from pathlib import Path

import pytest

from policypilot import cli, render

from test_digest import cli_run, mk, state_of


@pytest.mark.parametrize("start", ["=", "+", "-", "@"])
def test_memo_text_cannot_become_a_spreadsheet_formula(start):
    story = mk("S-01")
    story.quote = start + "1+1 appeals must be filed."
    row, = csv.DictReader(io.StringIO(render.trace_csv(state_of(story))))
    assert row["quote"] == "'" + story.quote
    assert row["story"] == "S-01" and not row["wsjf"].startswith("'")


def test_ordinary_text_is_exported_unchanged():
    story = mk("S-01")
    row, = csv.DictReader(io.StringIO(render.trace_csv(state_of(story))))
    assert row["quote"] == story.quote


def test_backlog_reports_when_the_scores_were_computed(tmp_path):
    out = cli_run(tmp_path)
    assert cli.main(["--out", out, "--as-of", "2027-03-01", "export"]) == 0
    text = (Path(out) / "backlog.md").read_text(encoding="utf-8")
    assert "Scored as of 2027-01-15." in text and "2027-03-01" not in text.splitlines()[4]


def test_eval_json_prints_a_parseable_report(capsys):
    assert cli.main(["eval", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["passed"] is True and "metrics" in report


def test_a_multiline_edit_stays_on_one_line_in_the_backlog(tmp_path):
    out = cli_run(tmp_path)
    assert cli.main(["--out", out, "edit", "S-01", "--reviewer", "V", "--field", "title",
                     "--value", "  Longer\nappeal   window "]) == 0
    assert cli.main(["--out", out, "export"]) == 0
    text = (Path(out) / "backlog.md").read_text(encoding="utf-8")
    assert "Longer appeal window\n" in text
