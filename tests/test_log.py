from policypilot import cli, render

from test_digest import cli_run


def test_log_on_a_fresh_run_says_nothing_is_logged(tmp_path, capsys):
    out = cli_run(tmp_path)
    capsys.readouterr()
    assert cli.main(["--out", out, "log"]) == 0
    assert "No decisions logged yet" in capsys.readouterr().out


def test_log_prints_entries_oldest_first(tmp_path, capsys):
    out = cli_run(tmp_path)
    assert cli.main(["--out", out, "approve", "S-01", "--reviewer", "Vinitha"]) == 0
    assert cli.main(["--out", out, "comment", "S-01", "--reviewer", "Priya", "--text", "check the manual"]) == 0
    capsys.readouterr()
    assert cli.main(["--out", out, "log"]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 2
    assert lines[0].startswith("#1 ") and "approve S-01 (Vinitha)" in lines[0]
    assert lines[1].startswith("#2 ") and "comment S-01 (Priya): check the manual" in lines[1]


def test_log_filters_by_story_ids_and_rejects_unknown_ones(tmp_path, capsys):
    out = cli_run(tmp_path)
    assert cli.main(["--out", out, "approve", "S-01", "--reviewer", "Vinitha"]) == 0
    assert cli.main(["--out", out, "approve", "S-02", "--reviewer", "Vinitha"]) == 0
    capsys.readouterr()
    assert cli.main(["--out", out, "log", "S-02"]) == 0
    text = capsys.readouterr().out
    assert "S-02" in text and "S-01" not in text
    assert cli.main(["--out", out, "log", "S-99"]) == 2
    assert "unknown story S-99" in capsys.readouterr().err


def test_log_filters_by_reviewer_and_keeps_the_newest_with_last(tmp_path, capsys):
    out = cli_run(tmp_path)
    assert cli.main(["--out", out, "approve", "S-01", "--reviewer", "Vinitha"]) == 0
    assert cli.main(["--out", out, "comment", "S-02", "--reviewer", "Priya", "--text", "one"]) == 0
    assert cli.main(["--out", out, "comment", "S-03", "--reviewer", "Priya", "--text", "two"]) == 0
    capsys.readouterr()
    assert cli.main(["--out", out, "log", "--reviewer", "Priya", "--last", "1"]) == 0
    text = capsys.readouterr().out
    assert "two" in text and "one" not in text and "Vinitha" not in text
    assert cli.main(["--out", out, "log", "--last", "0"]) == 2
    assert "--last" in capsys.readouterr().err


def test_log_says_when_a_filter_matches_nothing(tmp_path, capsys):
    out = cli_run(tmp_path)
    assert cli.main(["--out", out, "approve", "S-01", "--reviewer", "Vinitha"]) == 0
    capsys.readouterr()
    assert cli.main(["--out", out, "log", "S-02"]) == 0
    assert "No matching log entries" in capsys.readouterr().out


def test_log_text_rendering_handles_empty_details():
    log = [{"seq": 1, "at": "2027-01-15T00:00:00+00:00", "action": "approve",
            "story": "S-01", "reviewer": "V", "detail": ""}]
    text = render.log_text(log)
    assert text == "#1 2027-01-15T00:00:00+00:00  approve S-01 (V)"
