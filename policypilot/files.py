"""Writes that do not leave a half-written file behind, and a lock for updates.

The review state holds every human decision and the whole decision log, and a
memo file is the source text stories cite. Opening either one for writing
empties it first, so a full disk or an interrupted process could destroy it.
Two commands that each load the state, change it and save it can also drop one
another's decision, so updates take turns.
"""
from __future__ import annotations

import contextlib
import os
import stat
import tempfile
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt


@contextlib.contextmanager
def locked(path):
    """Hold an exclusive lock for path while the block runs.

    The lock is a sibling `<name>.lock` file that stays on disk; removing it
    would let two processes lock different files. The system releases the lock
    if a process dies. Without the parent directory there is nothing to guard.
    """
    target = Path(os.path.realpath(path))
    if not target.parent.is_dir():
        yield
        return
    with open(f"{target}.lock", "a+b") as handle:
        _lock(handle)
        try:
            yield
        finally:
            _unlock(handle)


def _lock(handle):
    if fcntl:
        fcntl.flock(handle, fcntl.LOCK_EX)  # waits for the other command
    else:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)  # gives up after about 10 seconds


def _unlock(handle):
    if fcntl:
        fcntl.flock(handle, fcntl.LOCK_UN)
    else:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def write_bytes(path, data: bytes, *, exclusive=False):
    """Write data to path, leaving what was there intact if the write fails.

    An existing file is replaced in one step by a finished temporary copy from
    the same directory. A new file that cannot be written completely is removed.
    With exclusive=True an existing path raises FileExistsError.
    """
    target = Path(path) if exclusive else Path(os.path.realpath(path))  # write through symlinks
    if exclusive or not target.exists():
        handle = target.open("xb")  # raises before anything is ours to clean up
        try:
            with handle:
                _write(handle, data)
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return
    if not os.access(target, os.W_OK):
        raise PermissionError(f"{target} is read-only")
    mode = stat.S_IMODE(target.stat().st_mode)
    fd, temp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            _write(handle, data)
        os.chmod(temp, mode)
        os.replace(temp, target)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def _write(handle, data):
    handle.write(data)
    handle.flush()
    os.fsync(handle.fileno())
