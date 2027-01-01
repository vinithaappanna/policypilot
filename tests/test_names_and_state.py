"""One person under two capitalizations, and review files that do not add up."""
import json
from pathlib import Path

import pytest

from policypilot import cli, digest, render

from test_digest import AS_OF, cli_run, mk, state_of


def test_digest_groups_an_owner_across_capitalizations():
    st = state_of(mk("S-02"), mk("S-01"), mk("S-03"))
    st.assign("S-01", "V", "Priya")
    st.assign("S-02", "V", "priya")
    st.assign("S-03", "V", "Ana")
    found = digest.build(st, AS_OF)["assignments"]
    assert [(name, [s.id for s in stories]) for name, stories in found] == [
        ("Ana", ["S-03"]), ("Priya", ["S-01", "S-02"])]


def test_log_reviewer_filter_ignores_capitalization():
    st = state_of(mk("S-01"))
    st.comment("S-01", "Vinitha", "ok")
    assert "comment S-01" in render.log_text(st.log, reviewer=" vinitha ")


@pytest.mark.parametrize("damage", [
    lambda d: d["status"].pop("S-05"),
    lambda d: d["status"].update({"S-99": "approved"}),
    lambda d: d["status"].update({"S-05": "Approved"}),
    lambda d: d["stories"].append(d["stories"][0]),
])
def test_a_state_file_that_does_not_add_up_is_refused_plainly(tmp_path, capsys, damage):
    out = cli_run(tmp_path)
    path = Path(out) / "review_state.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    damage(data)
    path.write_text(json.dumps(data), encoding="utf-8")
    before = path.read_bytes()
    capsys.readouterr()
    for command in (["show"], ["approve", "S-01", "--reviewer", "V"]):
        assert cli.main(["--out", out, *command]) == 2
        assert "is unreadable" in capsys.readouterr().err
    assert path.read_bytes() == before
