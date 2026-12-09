import json
from pathlib import Path

from policypilot import cli, coverage, evalrun, gate, mapper, pipeline, render

ROOT = Path(__file__).resolve().parent.parent


def shipped():
    result = pipeline.run()
    return result, coverage.build(result, mapper.load_map())


def test_shipped_corpus_covers_every_rule_system_and_kind():
    result, c = shipped()
    assert c["memos"] == 8 and len(c["rules"]) == 10
    assert c["uncovered_rules"] == [] and c["quiet_systems"] == []
    assert c["kinds_without_memos"] == [] and c["silent_memos"] == []
    # every story shows up under its rules and systems
    total_rule_hits = sum(len(r["stories"]) for r in c["rules"])
    assert total_rule_hits == sum(len(s.rules) for s in result.stories)
    # systems are sorted by load, heaviest first
    points = [s["points"] for s in c["systems"]]
    assert points == sorted(points, reverse=True)


def test_render_names_each_rule_and_system():
    _, c = shipped()
    text = coverage.render_text(c)
    assert "RULES (10): 10 covered, 0 uncovered" in text
    assert "R-INT-01 (intake)" in text and "SYSTEMS by load" in text
    assert "all 8 have at least one memo" in text


def _gap_setup(tmp_path):
    memos = tmp_path / "memos"
    memos.mkdir()
    (memos / "A-1.txt").write_text(
        "ID: A-1\nTitle: t\nTopic: appeals\n---\nAppeals must be filed within 60 days.",
        encoding="utf-8")
    (memos / "B-1.txt").write_text(
        "ID: B-1\nTitle: info\nTopic: notice\n---\nInstitutional claims are not affected by this change.",
        encoding="utf-8")
    smap = {"systems": {"appeals": "Appeals workflow", "edit-engine": "Claim edit engine"},
            "rules": [
                {"id": "R-APL-01", "system": "appeals", "kinds": ["appeals"], "description": "Deadlines"},
                {"id": "R-EDT-01", "system": "edit-engine", "kinds": ["telehealth"], "description": "Code edits"},
            ]}
    map_path = tmp_path / "map.json"
    map_path.write_text(json.dumps(smap), encoding="utf-8")
    return memos, map_path


def test_gaps_are_called_out(tmp_path):
    memos, map_path = _gap_setup(tmp_path)
    result = pipeline.run(str(memos), str(map_path))
    c = coverage.build(result, json.loads(map_path.read_text(encoding="utf-8")))
    assert [r["id"] for r in c["uncovered_rules"]] == ["R-EDT-01"]
    assert [s["id"] for s in c["quiet_systems"]] == ["edit-engine"]
    assert c["silent_memos"] == ["B-1"]
    missing = {k["kind"] for k in c["kinds_without_memos"]}
    assert "telehealth" in missing and "appeals" not in missing and "notice" not in missing
    text = coverage.render_text(c)
    assert "NO memo touches this rule: Code edits" in text
    assert "nothing touches it" in text
    assert "OBLIGATION KINDS WITH NO MEMO" in text
    assert "MEMOS WITH NO OBLIGATIONS" in text and "B-1" in text


def test_cli_coverage(tmp_path, capsys):
    assert cli.main(["coverage"]) == 0
    text = capsys.readouterr().out
    assert "COVERAGE: what 8 memos touch" in text and "RULES (10)" in text
    memos, map_path = _gap_setup(tmp_path)
    assert cli.main(["--memos", str(memos), "--map", str(map_path), "coverage"]) == 0
    assert "1 covered, 1 uncovered" in capsys.readouterr().out


def test_site_has_a_coverage_section_and_escapes(tmp_path):
    result = pipeline.run()
    st = gate.ReviewState(result.stories, result.memos_by_id)
    smap = mapper.load_map()
    smap["systems"]["intake"] = "<script>alert()</script>"
    page = render.site_html(st, result, evalrun.evaluate(result), smap)
    assert "Platform coverage" in page and "Load (points)" in page
    assert "<script>alert" not in page and "&lt;script&gt;" in page
