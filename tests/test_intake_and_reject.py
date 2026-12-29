"""Byte order marks on memo files, and declining a story others wait on."""
from pathlib import Path

from policypilot import cli
from policypilot.memos import load_corpus

from test_digest import cli_run, mk, state_of

MEMO = "ID: A-1\r\nTitle: t\r\nTopic: appeals\r\n---\r\nAppeals must be filed within 60 days."


def test_a_memo_saved_with_a_byte_order_mark_loads(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"\xef\xbb\xbf" + MEMO.encode())
    memo, = load_corpus(tmp_path)
    assert memo.id == "A-1" and memo.sentences[0].text == "Appeals must be filed within 60 days."


def test_refresh_and_diff_accept_a_byte_order_mark(tmp_path):
    folder, out = tmp_path / "memos", str(tmp_path / "out")
    folder.mkdir()
    (folder / "a.txt").write_text(MEMO, encoding="utf-8")
    revised = tmp_path / "v2.txt"
    revised.write_text(MEMO.replace("60", "90"), encoding="utf-8-sig")
    base = ["--memos", str(folder), "--out", out]
    assert cli.main(base + ["diff", str(folder / "a.txt"), str(revised)]) == 0
    assert cli.main(base + ["run"]) == 0
    assert cli.main(base + ["refresh", str(revised)]) == 0
    assert cli.main(base + ["show"]) == 0


def test_reject_names_the_stories_left_waiting():
    st = state_of(mk("S-01"), mk("S-02"), mk("S-03"), mk("S-04"))
    st.depends("S-02", "V", ["S-01"])
    st.depends("S-03", "V", ["S-01"])
    st.reject("S-03", "V", "later")
    assert st.reject("S-01", "V", "later") == ["S-02"]
    assert st.reject("S-04", "V", "later") == []


def test_reject_warns_on_the_command_line(tmp_path, capsys):
    out = cli_run(tmp_path)
    assert cli.main(["--out", out, "depends", "S-04", "--reviewer", "V", "--needs", "S-05"]) == 0
    capsys.readouterr()
    assert cli.main(["--out", out, "reject", "S-05", "--reviewer", "V", "--reason", "later"]) == 0
    text = capsys.readouterr().out
    assert "still waiting on S-05: S-04" in text and "depends --drop S-05" in text
