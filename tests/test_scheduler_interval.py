"""Scheduler interval durability and no-extra-cycle regressions (issue #144)."""

from __future__ import annotations

import os
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from news_bulletin_playlist.engine import EngineCycleResult, EngineScheduler, OperationalStatus
from news_bulletin_playlist.engine_runtime import EngineLifecycleController, _load_scheduler_interval
from news_bulletin_playlist.scheduler_interval import (
    INTERVAL_FILENAME,
    SchedulerIntervalError,
    SchedulerIntervalStore,
    parse_interval_seconds,
)

NOW = datetime(2026, 12, 14, 6, 0, tzinfo=UTC)


@pytest.mark.parametrize("value", ["", "59", "-1", "60.0", " 60", "١٢٣", "2147483648"])
def test_interval_input_is_bounded(value: str) -> None:
    with pytest.raises(ValueError, match="Invalid scheduler interval"):
        parse_interval_seconds(value)


def test_interval_precedence_and_no_implicit_migration(tmp_path: Path) -> None:
    default = _load_scheduler_interval(tmp_path, {})
    assert default.setting.seconds == 600
    assert default.setting.source == "default"
    assert not (tmp_path / INTERVAL_FILENAME).exists()
    env = {"NEWS_PLAYLIST_INTERVAL_SECONDS": "900"}
    configured = _load_scheduler_interval(tmp_path, env)
    assert configured.setting.seconds == 900
    assert configured.setting.source == "environment"
    assert not (tmp_path / INTERVAL_FILENAME).exists()
    assert configured.save(1200)
    assert (tmp_path / INTERVAL_FILENAME).read_bytes() == b"1200\n"
    assert _load_scheduler_interval(tmp_path, env).setting == configured.setting
    assert _load_scheduler_interval(
        tmp_path, {"NEWS_PLAYLIST_INTERVAL_SECONDS": "invalid"}
    ).setting == configured.setting
    assert _load_scheduler_interval(tmp_path, {}).setting == configured.setting
    with pytest.raises(SchedulerIntervalError, match="changed"):
        default.save(600)
    assert SchedulerIntervalStore(tmp_path).load() == 1200


@pytest.mark.parametrize("raw", [b"", b"59\n", b"600", b"600\n900\n", b"2147483648\n"])
def test_invalid_saved_interval_does_not_fall_back(tmp_path: Path, raw: bytes) -> None:
    (tmp_path / INTERVAL_FILENAME).write_bytes(raw)
    with pytest.raises(SchedulerIntervalError, match="invalid or unreadable"):
        _load_scheduler_interval(tmp_path, {"NEWS_PLAYLIST_INTERVAL_SECONDS": "900"})


def test_symlink_is_not_a_saved_interval(tmp_path: Path) -> None:
    target = tmp_path / "unrelated"
    target.write_bytes(b"600\n")
    (tmp_path / INTERVAL_FILENAME).symlink_to(target)
    with pytest.raises(SchedulerIntervalError):
        SchedulerIntervalStore(tmp_path).load()
    with pytest.raises(SchedulerIntervalError):
        SchedulerIntervalStore(tmp_path).save(expected=None, seconds=900)
    assert target.read_bytes() == b"600\n"


def test_uncertain_directory_sync_is_read_back_without_replacing_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _load_scheduler_interval(tmp_path, {})
    real_fsync = os.fsync

    def fail_directory(fd: int) -> None:
        import stat

        if stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError("fixture")
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", fail_directory)
    assert not config.save(900)
    assert config.setting.seconds == 900
    assert config.store.load() == 900
    assert not config.save(900)
    monkeypatch.setattr(os, "fsync", real_fsync)
    assert config.save(900)


def test_failed_publication_preserves_previous_interval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _load_scheduler_interval(tmp_path, {})
    assert config.save(900)

    def fail_replace(*args, **kwargs):
        raise OSError("fixture")

    monkeypatch.setattr(os, "replace", fail_replace)
    with pytest.raises(SchedulerIntervalError, match="publication not confirmed"):
        config.save(1200)
    assert config.setting.seconds == 900
    assert config.store.load() == 900


class _Runner:
    def __init__(self) -> None:
        self.started = threading.Event()
        self.release = threading.Event()
        self.calls = 0

    def run_cycle(self) -> EngineCycleResult:
        self.calls += 1
        self.started.set()
        assert self.release.wait(timeout=3)
        return EngineCycleResult(NOW, NOW, True, (), ())


class _Status(OperationalStatus):
    def __init__(self) -> None:
        super().__init__(configured=True)
        self.finished = threading.Event()

    def finish_cycle(
        self, result: EngineCycleResult, *, next_run_at: datetime | None
    ) -> None:
        super().finish_cycle(result, next_run_at=next_run_at)
        self.finished.set()


def test_cadence_rearm_during_cycle_and_wait_does_not_wake_provider() -> None:
    runner = _Runner()
    status = _Status()
    scheduler = EngineScheduler(runner, status, interval=timedelta(minutes=10), clock=lambda: NOW)
    stop = threading.Event()
    worker = threading.Thread(target=scheduler.run, args=(stop,))
    worker.start()
    try:
        assert runner.started.wait(2)
        scheduler.set_interval(timedelta(minutes=20))
        assert status.snapshot().running
        assert status.snapshot().next_run_at is None
        assert runner.calls == 1
        assert not scheduler._wake_event.is_set()

        runner.release.set()
        assert status.finished.wait(2)
        assert status.snapshot().next_run_at == NOW + timedelta(minutes=20)
        scheduler.set_interval(timedelta(minutes=5))
        assert status.snapshot().next_run_at == NOW + timedelta(minutes=5)
        assert not scheduler._wake_event.is_set()
        assert runner.calls == 1
    finally:
        runner.release.set()
        stop.set()
        scheduler.wake()
        worker.join(timeout=3)
    assert not worker.is_alive()
    assert runner.calls == 1
    assert status.snapshot().next_run_at is None


def test_cadence_change_without_active_scheduler_does_not_start_one() -> None:
    runner = _Runner()
    controller = EngineLifecycleController(runner, interval=timedelta(minutes=10))
    controller.set_interval(timedelta(minutes=5))
    assert controller.interval == timedelta(minutes=5)
    assert controller.scheduler is None
    assert runner.calls == 0
    controller.hold_for_inspection()
    controller.set_interval(timedelta(minutes=20))
    assert controller.interval == timedelta(minutes=5)
    assert controller.scheduler is None
