"""Durable installation-local scheduler cadence; no playlist/provider state changes."""

from __future__ import annotations

import os
import re
import tempfile
from contextlib import suppress
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from news_bulletin_playlist.data_root_io import DataRootIOError, _locked_root, _read_regular
from news_bulletin_playlist.private_persistence import ensure_private_created

INTERVAL_FILENAME = "scheduler-interval-v1"
MIN_INTERVAL_SECONDS = 60
MAX_INTERVAL_SECONDS = 2_147_483_647


class SchedulerIntervalError(RuntimeError):
    """The persisted cadence could not be validated or published."""


def parse_interval_seconds(value: str) -> int:
    if re.fullmatch(r"[0-9]{1,10}", value) is None:
        raise ValueError("Invalid scheduler interval")
    seconds = int(value)
    if not MIN_INTERVAL_SECONDS <= seconds <= MAX_INTERVAL_SECONDS:
        raise ValueError("Invalid scheduler interval")
    return seconds


@dataclass(frozen=True, slots=True)
class SchedulerIntervalSetting:
    interval: timedelta
    source: str

    @property
    def seconds(self) -> int:
        return int(self.interval.total_seconds())


class SchedulerIntervalStore:
    """One versioned scalar file, absent until explicitly saved by the operator."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def _load_locked(self, fd: int) -> int | None:
        try:
            os.stat(INTERVAL_FILENAME, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            return None
        try:
            raw = _read_regular(fd, INTERVAL_FILENAME, 11)
            if not raw.endswith(b"\n"):
                raise ValueError("Invalid cadence record")
            return parse_interval_seconds(raw[:-1].decode("ascii"))
        except OSError, DataRootIOError, ValueError:
            raise SchedulerIntervalError(
                "Stored scheduler interval is invalid or unreadable"
            ) from None

    def load(self) -> int | None:
        try:
            with _locked_root(self.root) as fd:
                return self._load_locked(fd)
        except OSError, DataRootIOError:
            raise SchedulerIntervalError("Scheduler interval data root is unavailable") from None

    def save(self, *, expected: int | None, seconds: int) -> bool:
        """CAS and atomic publication; False means observed new value, durability uncertain."""
        if type(seconds) is not int or not MIN_INTERVAL_SECONDS <= seconds <= MAX_INTERVAL_SECONDS:
            raise ValueError("Invalid scheduler interval")
        temporary: Path | None = None
        try:
            with _locked_root(self.root) as fd:
                if self._load_locked(fd) != expected:
                    raise SchedulerIntervalError(
                        "Stored scheduler interval changed; restart and inspect"
                    )
                if expected == seconds:
                    # An explicit repeat can confirm directory durability after an
                    # earlier observed-but-unconfirmed rename without replacing it.
                    try:
                        os.fsync(fd)
                    except OSError:
                        return False
                    return True
                try:
                    with tempfile.NamedTemporaryFile(
                        dir=self.root, prefix=".scheduler-interval-", delete=False
                    ) as handle:
                        temporary = Path(handle.name)
                        ensure_private_created(handle.fileno())
                        handle.write(f"{seconds}\n".encode("ascii"))
                        handle.flush()
                        os.fsync(handle.fileno())
                    os.replace(temporary.name, INTERVAL_FILENAME, src_dir_fd=fd, dst_dir_fd=fd)
                    os.fsync(fd)
                except OSError:
                    # Never retry an ambiguous publish. Read back once under the same lock.
                    if self._load_locked(fd) == seconds:
                        return False
                    raise SchedulerIntervalError(
                        "Scheduler interval publication not confirmed"
                    ) from None
                return True
        except OSError, DataRootIOError:
            raise SchedulerIntervalError("Scheduler interval data root is unavailable") from None
        finally:
            if temporary is not None:
                with suppress(OSError):
                    temporary.unlink(missing_ok=True)


class SchedulerIntervalConfiguration:
    """Current runtime setting plus the exact saved value expected by the next write."""

    def __init__(
        self,
        store: SchedulerIntervalStore,
        *,
        saved_seconds: int | None,
        setting: SchedulerIntervalSetting,
    ) -> None:
        self.store = store
        self.saved_seconds = saved_seconds
        self.setting = setting

    def save(self, seconds: int) -> bool:
        durable = self.store.save(expected=self.saved_seconds, seconds=seconds)
        self.saved_seconds = seconds
        self.setting = SchedulerIntervalSetting(timedelta(seconds=seconds), "saved")
        return durable
