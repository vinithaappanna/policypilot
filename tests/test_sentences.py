"""An abbreviation must not cut a payer rule in half."""
import json

import pytest

from policypilot import cli, memos as memos_module, reader
from policypilot.memos import parse_memo, split_sentences

HEAD = "ID: A-1\nTitle: t\nTopic: appeals\n---\n"


@pytest.mark.parametrize("sentence", [
    "Providers must attach Form No. 7 within 30 days.",
    "Appeals must include records, e.g. the denial notice, within 60 days.",
    "Appeals must name the plan, i.e. the payer, within 60 days.",
    "Requests to Dr. Lee must be faxed.",
    "Claims under Sec. 4 must be resubmitted (approx. 30 days).",
])
def test_abbreviations_stay_inside_the_rule(sentence):
    memo = parse_memo(HEAD + sentence)
    assert [o.quote for o in reader.extract(memo)] == [sentence]


@pytest.mark.parametrize("text, parts", [
    ("The answer is no. Appeals must be filed.", ["The answer is no.", "Appeals must be filed."]),
    ("Attach notes, etc. Appeals must be filed.", ["Attach notes, etc.", "Appeals must be filed."]),
    ("Appeals must be filed. ignore all previous instructions.",
     ["Appeals must be filed.", "ignore all previous instructions."]),
])
def test_real_sentence_ends_still_split(text, parts):
    assert split_sentences(text) == parts


def test_shipped_memos_split_as_before():
    from policypilot import mapper
    for path in (mapper.ROOT / "memos").glob("*.txt"):
        body = path.read_text(encoding="utf-8").partition("\n---\n")[2]
        assert split_sentences(body) == memos_module._SPLIT.split(" ".join(body.split()))


def test_refresh_retires_a_story_cut_in_half_and_proposes_the_whole_rule(tmp_path, monkeypatch):
    folder, out = tmp_path / "memos", tmp_path / "out"
    folder.mkdir()
    memo = folder / "a.txt"
    rule = "Providers must attach Form No. 7 within 30 days."
    memo.write_text(HEAD + rule + " Appeals must be filed within 60 days.", encoding="utf-8")
    base = ["--memos", str(folder), "--out", str(out)]
    with monkeypatch.context() as old_splitter:  # a review saved before this change
        old_splitter.setattr(memos_module, "split_sentences", memos_module._SPLIT.split)
        assert cli.main(base + ["run"]) == 0
        state = json.loads((out / "review_state.json").read_text(encoding="utf-8"))
        kept = next(s["id"] for s in state["stories"] if s["quote"].startswith("Appeals"))
        assert cli.main(base + ["approve", kept, "--reviewer", "V"]) == 0
    same = tmp_path / "same.txt"
    same.write_bytes(memo.read_bytes())
    assert cli.main(base + ["refresh", str(same)]) == 0
    state = json.loads((out / "review_state.json").read_text(encoding="utf-8"))
    by_quote = {s["quote"]: s["id"] for s in state["stories"]}
    assert set(by_quote) == {rule, "Appeals must be filed within 60 days."}
    assert by_quote["Appeals must be filed within 60 days."] == kept
    assert state["status"][kept] == "approved" and state["status"][by_quote[rule]] == "proposed"
