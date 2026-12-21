"""Writes that do not leave a half-written file behind.

The review state holds every human decision and the whole decision log, and a
memo file is the source text stories cite. Opening either one for writing
empties it first, so a full disk or an interrupted process could destroy it.
"""
from __future__ import annotations

import os
import stat
import tempfile
from pathlib import Path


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
