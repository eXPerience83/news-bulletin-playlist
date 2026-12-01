"""Security contracts of shared data-root I/O, independent of migration staging."""

from __future__ import annotations

import fcntl
import os
from pathlib import Path

import pytest

from news_bulletin_playlist.data_root_io import DataRootIOError, _locked_root, _read_regular


def test_lock_is_exclusive_and_released(tmp_path: Path) -> None:
    with _locked_root(tmp_path):
        other = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            with pytest.raises(BlockingIOError):
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(other)
    with _locked_root(tmp_path):
        pass
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("kind", ["missing", "symlink", "file"])
def test_unsafe_root_is_not_created_or_followed(tmp_path: Path, kind: str) -> None:
    root = tmp_path / "root"
    target = tmp_path / "target"
    if kind == "symlink":
        target.mkdir()
        root.symlink_to(target, target_is_directory=True)
    elif kind == "file":
        root.write_bytes(b"untouched")
    with pytest.raises(DataRootIOError, match="non-symlink data root"), _locked_root(root):
        pytest.fail("Unsafe root reached locked I/O")
    if kind == "missing":
        assert not root.exists()
    elif kind == "symlink":
        assert root.is_symlink() and list(target.iterdir()) == []
    else:
        assert root.read_bytes() == b"untouched"


def test_replaced_root_is_rejected_after_lock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "root"
    root.mkdir()
    original = fcntl.flock

    def replace_root(fd: int, operation: int) -> None:
        original(fd, operation)
        root.rename(tmp_path / "original")
        root.mkdir()

    monkeypatch.setattr(fcntl, "flock", replace_root)
    with pytest.raises(DataRootIOError, match="changed while acquiring lock"), _locked_root(root):
        pytest.fail("Replacement directory reached locked I/O")


def test_read_regular_accepts_exact_limit_without_writes(tmp_path: Path) -> None:
    path = tmp_path / "state"
    path.write_bytes(b"1234")
    with _locked_root(tmp_path) as fd:
        assert _read_regular(fd, path.name, 4) == b"1234"
    assert path.read_bytes() == b"1234"


@pytest.mark.parametrize("kind", ["missing", "symlink", "directory", "empty", "oversize"])
def test_read_regular_rejects_unsafe_or_unbounded_input(tmp_path: Path, kind: str) -> None:
    path = tmp_path / "state"
    if kind == "symlink":
        target = tmp_path / "target"
        target.write_bytes(b"abcd")
        path.symlink_to(target)
    elif kind == "directory":
        path.mkdir()
    elif kind == "empty":
        path.touch()
    elif kind == "oversize":
        path.write_bytes(b"12345")
    with _locked_root(tmp_path) as fd, pytest.raises(DataRootIOError):
        _read_regular(fd, path.name, 4)
    if kind == "symlink":
        assert path.is_symlink() and target.read_bytes() == b"abcd"
    elif kind == "oversize":
        assert path.read_bytes() == b"12345"


def test_read_regular_opens_nonblocking_and_rejects_fifo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fifo = tmp_path / "state"
    os.mkfifo(fifo)
    original = os.open

    def checked_open(path, flags, *args, **kwargs):
        if path == fifo.name:
            assert flags & os.O_NONBLOCK
            assert flags & os.O_NOFOLLOW
        return original(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", checked_open)
    with _locked_root(tmp_path) as fd, pytest.raises(DataRootIOError, match="not a regular file"):
        _read_regular(fd, fifo.name, 4)
