"""Shared Linux data-root locking and bounded, non-following file reads.

Directory flock coordinates cooperating writers only. Callers must establish
any required offline exclusivity separately.
"""

from __future__ import annotations

import fcntl
import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


class DataRootIOError(ValueError):
    """Unsafe or unreadable local data-root evidence."""


@contextmanager
def _locked_root(root: Path) -> Iterator[int]:
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(root, flags)
    except OSError as exc:
        raise DataRootIOError("expected existing, non-symlink data root") from exc
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            before = os.fstat(fd)
            current = root.lstat()
            if not stat.S_ISDIR(current.st_mode) or (before.st_dev, before.st_ino) != (
                current.st_dev,
                current.st_ino,
            ):
                raise DataRootIOError("data root changed while acquiring lock")
        except OSError as exc:
            raise DataRootIOError("could not lock or verify data root") from exc
        yield fd
    finally:
        os.close(fd)


def _read_regular(dir_fd: int, filename: str, limit: int) -> bytes:
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(filename, flags, dir_fd=dir_fd)
    except OSError as exc:
        raise DataRootIOError(f"missing or unsafe data-root file: {filename}") from exc
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise DataRootIOError("data-root file is not a regular file")
        with os.fdopen(fd, "rb", closefd=False) as handle:
            payload = handle.read(limit + 1)
        if not 0 < len(payload) <= limit:
            raise DataRootIOError("invalid data-root file size")
        return payload
    finally:
        os.close(fd)

