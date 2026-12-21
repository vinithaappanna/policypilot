"""A write that fails partway must not damage saved work."""
import os
import stat
from pathlib import Path

import pytest

from policypilot import cli, files, pdf

ROOT = Path(__file__).resolve().parents[1]
V2 = ROOT / "data" / "revisions" / "TF-2027-02.v2.txt"


def disk_full(*_args):
    raise OSError(28, "No space left on device")


@pytest.fixture
def review(tmp_path):
    memos, out = tmp_path / "memos", tmp_path / "out"
    memos.mkdir()
    for memo in (ROOT / "memos").glob("*.txt"):
        (memos / memo.name).write_bytes(memo.read_bytes())
    base = ["--memos", str(memos), "--out", str(out)]
    assert cli.main(base + ["run"]) == 0
    assert cli.main(base + ["approve", "S-01", "--reviewer", "V"]) == 0
    return base, memos, out / "review_state.json"


def test_a_failed_save_keeps_the_previous_state(review, monkeypatch, capsys):
    base, _memos, state = review
    before = state.read_bytes()
    monkeypatch.setattr(files.os, "fsync", disk_full)
    capsys.readouterr()
    assert cli.main(base + ["comment", "S-02", "--reviewer", "V", "--text", "hi"]) == 2
    out = capsys.readouterr()
    assert "No space left" in out.err and "comment recorded" not in out.out
    assert state.read_bytes() == before
    assert [p.name for p in state.parent.iterdir()] == ["review_state.json"]


def test_a_failed_first_run_leaves_no_partial_state(tmp_path, monkeypatch):
    monkeypatch.setattr(files.os, "fsync", disk_full)
    assert cli.main(["--out", str(tmp_path), "run"]) == 2
    assert list(tmp_path.iterdir()) == []
    monkeypatch.undo()
    assert cli.main(["--out", str(tmp_path), "run"]) == 0  # nothing stands in the way


def test_replacing_keeps_permissions_and_symlinks(tmp_path):
    real, link = tmp_path / "real.json", tmp_path / "link.json"
    real.write_text("old")
    real.chmod(0o640)
    link.symlink_to(real)
    files.write_bytes(link, b"new")
    assert link.is_symlink() and real.read_bytes() == b"new"
    assert stat.S_IMODE(real.stat().st_mode) == 0o640


def test_exclusive_write_never_replaces(tmp_path):
    target = tmp_path / "a"
    target.write_text("old")
    with pytest.raises(FileExistsError):
        files.write_bytes(target, b"new", exclusive=True)
    assert target.read_text() == "old"


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="needs a non-root POSIX user")
def test_a_read_only_file_is_not_replaced(tmp_path):
    target = tmp_path / "a"
    target.write_text("old")
    target.chmod(0o400)
    with pytest.raises(PermissionError):
        files.write_bytes(target, b"new")
    assert target.read_text() == "old"


def test_refresh_puts_the_old_memo_back_when_the_state_cannot_be_saved(review, monkeypatch):
    base, memos, state = review
    memo = memos / "TF-2027-02.txt"
    before_memo, before_state = memo.read_bytes(), state.read_bytes()
    real_write = files.write_bytes

    def fail_on_state(path, data, **kwargs):
        if Path(path).name == "review_state.json":
            disk_full()
        real_write(path, data, **kwargs)

    monkeypatch.setattr(files, "write_bytes", fail_on_state)
    assert cli.main(base + ["refresh", str(V2)]) == 2
    assert memo.read_bytes() == before_memo and state.read_bytes() == before_state
    monkeypatch.undo()
    assert cli.main(base + ["refresh", str(V2)]) == 0  # the retry sees a real revision
    assert memo.read_bytes() != before_memo


def test_a_failed_ingest_leaves_no_partial_memo(review, monkeypatch):
    base, memos, _state = review
    monkeypatch.setattr(pdf, "extract_text", lambda _p: "Plans must reply within 72 hours.\n")
    monkeypatch.setattr(files.os, "fsync", disk_full)
    args = ["ingest", "memo.pdf", "--id", "PA-2027-99", "--title", "T", "--topic"]
    from policypilot.models import KINDS
    assert cli.main(base + args + [sorted(KINDS)[0]]) == 2
    assert not (memos / "PA-2027-99.txt").exists()
    assert not list(memos.glob(".*"))
