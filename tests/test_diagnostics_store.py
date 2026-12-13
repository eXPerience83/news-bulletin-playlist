from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from news_bulletin_playlist.diagnostics import (
    DiagnosticEventStore,
    DiagnosticSeverity,
)
from news_bulletin_playlist.persistence import (
    DATABASE_FORMAT_VERSION,
    PersistenceError,
    SQLiteStore,
)

NOW = datetime(2026, 9, 2, 10, 0, tzinfo=UTC)


def _stores(
    tmp_path: Path,
    *,
    retention_days: int = 30,
    max_events: int = 10_000,
) -> tuple[SQLiteStore, DiagnosticEventStore]:
    path = tmp_path / "data" / "state.sqlite3"
    operational = SQLiteStore(path)
    operational.initialize()
    diagnostics = DiagnosticEventStore(
        path,
        retention_days=retention_days,
        max_events=max_events,
    )
    diagnostics.initialize()
    return operational, diagnostics


def test_diagnostics_survive_store_recreation_and_share_application_database(
    tmp_path: Path,
) -> None:
    operational, diagnostics = _stores(tmp_path)
    assert operational.format_version() == DATABASE_FORMAT_VERSION == 3

    event_id = diagnostics.record(
        occurred_at=NOW,
        severity=DiagnosticSeverity.WARNING,
        component="spotify.reconcile",
        event_name="playlist_readback_degraded",
        cycle_id="cycle-20260902T100000Z",
        source_id="rne",
        playlist_id="spain_spanish_news",
        details={
            "phase": "readback",
            "unavailable_count": 1,
            "desired_count": 74,
            "verification_outcome": "attested",
        },
    )

    restarted = DiagnosticEventStore(diagnostics.path)
    restarted.initialize()
    events = restarted.list_events()

    assert len(events) == 1
    event = events[0]
    assert event.event_id == event_id
    assert event.occurred_at == NOW
    assert event.severity is DiagnosticSeverity.WARNING
    assert event.component == "spotify.reconcile"
    assert event.event_name == "playlist_readback_degraded"
    assert event.cycle_id == "cycle-20260902T100000Z"
    assert event.source_id == "rne"
    assert event.playlist_id == "spain_spanish_news"
    assert event.details == {
        "desired_count": 74,
        "phase": "readback",
        "unavailable_count": 1,
        "verification_outcome": "attested",
    }


def test_diagnostic_details_are_allow_listed_and_reject_secret_shaped_fields(
    tmp_path: Path,
) -> None:
    _, diagnostics = _stores(tmp_path)
    sentinel = "access-token-sentinel-never-persist"

    with pytest.raises(ValueError, match="unknown key: access_token"):
        diagnostics.record(
            occurred_at=NOW,
            severity=DiagnosticSeverity.ERROR,
            component="spotify.auth",
            event_name="authorization_failed",
            details={"access_token": sentinel},  # type: ignore[dict-item]
        )

    assert diagnostics.list_events() == ()
    assert sentinel.encode() not in diagnostics.path.read_bytes()


def test_allowed_text_key_still_rejects_unlisted_secret_value(tmp_path: Path) -> None:
    _, diagnostics = _stores(tmp_path)
    sentinel = "access-token-sentinel-never-persist"

    with pytest.raises(ValueError, match="phase contains an unsupported label"):
        diagnostics.record(
            occurred_at=NOW,
            severity=DiagnosticSeverity.ERROR,
            component="spotify.auth",
            event_name="authorization_failed",
            details={"phase": sentinel},
        )

    assert diagnostics.list_events() == ()
    assert sentinel.encode() not in diagnostics.path.read_bytes()


def test_diagnostic_row_cap_evicts_oldest_events_deterministically(tmp_path: Path) -> None:
    _, diagnostics = _stores(tmp_path, max_events=3)

    for index in range(5):
        diagnostics.record(
            occurred_at=NOW + timedelta(seconds=index),
            severity=DiagnosticSeverity.INFO,
            component="engine",
            event_name=f"cycle_{index}",
            details={"episode_count": index},
        )

    events = diagnostics.list_events(limit=10)
    assert [event.event_name for event in events] == ["cycle_4", "cycle_3", "cycle_2"]


def test_diagnostic_filters_are_bounded_and_newest_first(tmp_path: Path) -> None:
    _, diagnostics = _stores(tmp_path)
    diagnostics.record(
        occurred_at=NOW - timedelta(minutes=2),
        severity=DiagnosticSeverity.ERROR,
        component="source.collect",
        event_name="source_failed",
        source_id="rne",
        details={"http_status": 503},
    )
    diagnostics.record(
        occurred_at=NOW - timedelta(minutes=1),
        severity=DiagnosticSeverity.WARNING,
        component="spotify.reconcile",
        event_name="playlist_degraded",
        playlist_id="spain_spanish_news",
        details={"unavailable_count": 1},
    )
    diagnostics.record(
        occurred_at=NOW,
        severity=DiagnosticSeverity.INFO,
        component="source.collect",
        event_name="source_recovered",
        source_id="rne",
        details={"episode_count": 5},
    )

    rne_events = diagnostics.list_events(source_id="rne", limit=10)
    assert [event.event_name for event in rne_events] == [
        "source_recovered",
        "source_failed",
    ]
    warning_events = diagnostics.list_events(
        severity=DiagnosticSeverity.WARNING,
        since=NOW - timedelta(minutes=5),
        limit=10,
    )
    assert [event.event_name for event in warning_events] == ["playlist_degraded"]

    with pytest.raises(ValueError, match="between 1 and 500"):
        diagnostics.list_events(limit=501)


def test_bounded_event_snapshot_reports_truncation_from_the_same_query(tmp_path: Path) -> None:
    _, diagnostics = _stores(tmp_path)
    for index in range(3):
        diagnostics.record(
            occurred_at=NOW + timedelta(seconds=index),
            severity=DiagnosticSeverity.INFO,
            component="engine",
            event_name=f"cycle_{index}",
        )

    exact_events, exact_truncated = diagnostics.list_events_with_truncation(limit=3)
    bounded_events, bounded_truncated = diagnostics.list_events_with_truncation(limit=2)

    assert [event.event_name for event in exact_events] == ["cycle_2", "cycle_1", "cycle_0"]
    assert exact_truncated is False
    assert [event.event_name for event in bounded_events] == ["cycle_2", "cycle_1"]
    assert bounded_truncated is True


def test_bounded_event_snapshot_applies_filters_to_events_and_truncation(tmp_path: Path) -> None:
    _, diagnostics = _stores(tmp_path)
    for index in range(3):
        diagnostics.record(
            occurred_at=NOW + timedelta(seconds=index),
            severity=DiagnosticSeverity.WARNING,
            component="engine",
            event_name=f"rne_{index}",
            source_id="rne",
        )
    diagnostics.record(
        occurred_at=NOW + timedelta(seconds=4),
        severity=DiagnosticSeverity.WARNING,
        component="engine",
        event_name="other_source",
        source_id="ser",
    )

    events, truncated = diagnostics.list_events_with_truncation(
        source_id="rne", severity=DiagnosticSeverity.WARNING, limit=2
    )

    assert [event.event_name for event in events] == ["rne_2", "rne_1"]
    assert truncated is True


def test_bounded_event_snapshot_is_not_changed_by_a_later_insert_or_prune(tmp_path: Path) -> None:
    _, diagnostics = _stores(tmp_path)
    event_ids = [
        diagnostics.record(
            occurred_at=NOW + timedelta(seconds=index),
            severity=DiagnosticSeverity.INFO,
            component="engine",
            event_name=f"cycle_{index}",
        )
        for index in range(3)
    ]

    events, truncated = diagnostics.list_events_with_truncation(limit=2)
    diagnostics.record(
        occurred_at=NOW + timedelta(seconds=4),
        severity=DiagnosticSeverity.INFO,
        component="engine",
        event_name="later_insert",
    )
    with sqlite3.connect(diagnostics.path) as connection:
        connection.execute("DELETE FROM diagnostic_events WHERE event_id = ?", (event_ids[0],))

    assert [event.event_name for event in events] == ["cycle_2", "cycle_1"]
    assert truncated is True


def test_complete_bounded_snapshot_is_not_truncated_by_a_later_insert(tmp_path: Path) -> None:
    _, diagnostics = _stores(tmp_path)
    for index in range(2):
        diagnostics.record(
            occurred_at=NOW + timedelta(seconds=index),
            severity=DiagnosticSeverity.INFO,
            component="engine",
            event_name=f"cycle_{index}",
        )

    events, truncated = diagnostics.list_events_with_truncation(limit=2)
    diagnostics.record(
        occurred_at=NOW + timedelta(seconds=3),
        severity=DiagnosticSeverity.INFO,
        component="engine",
        event_name="later_insert",
    )

    assert [event.event_name for event in events] == ["cycle_1", "cycle_0"]
    assert truncated is False


def test_diagnostics_initialize_is_idempotent(tmp_path: Path) -> None:
    _, diagnostics = _stores(tmp_path)
    diagnostics.initialize()
    diagnostics.initialize()

    with sqlite3.connect(diagnostics.path) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
    assert "diagnostic_events" in tables
    assert "playlist_state" in tables
    assert "source_runs" not in tables
    assert "playlist_runs" not in tables


def test_initialization_writer_contention_closes_connection_and_leaves_reads_available(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, diagnostics = _stores(tmp_path)
    connect = sqlite3.connect
    connections: list[sqlite3.Connection] = []
    closed: list[sqlite3.Connection] = []

    class Connection(sqlite3.Connection):
        def execute(self, sql, parameters=(), /):
            # Exercise a genuine busy failure without waiting the production five seconds.
            if sql == "PRAGMA busy_timeout=5000":
                sql = "PRAGMA busy_timeout=0"
            return super().execute(sql, parameters)

        def close(self) -> None:
            closed.append(self)
            super().close()

    def open_connection(*args, **kwargs):
        connection = connect(*args, **kwargs, factory=Connection)
        connections.append(connection)
        return connection

    with connect(diagnostics.path) as writer:
        writer.execute("BEGIN IMMEDIATE")
        monkeypatch.setattr(sqlite3, "connect", open_connection)
        # Read-only diagnostics do not reserve the writer or interfere with the contender.
        assert diagnostics.list_events() == ()
        with pytest.raises(PersistenceError) as raised:
            diagnostics.initialize()
        cause = raised.value.__cause__
        assert isinstance(cause, sqlite3.OperationalError)
        assert cause.sqlite_errorname == "SQLITE_BUSY"
        assert connections == closed
    writer.close()
    diagnostics.initialize()
    assert connections == closed


@pytest.mark.parametrize("export", [False, True])
def test_historical_metadata_outcome_remains_readable_without_rewriting(
    tmp_path: Path, export: bool
) -> None:
    _, diagnostics = _stores(tmp_path)
    details = {
        "metadata_outcome": "applied_without_attribution",
        "operation": "playlist_metadata",
        "outcome": "applied",
    }
    historical_json = json.dumps(details)
    with sqlite3.connect(diagnostics.path) as connection:
        cursor = connection.execute(
            "INSERT INTO diagnostic_events "
            "(occurred_at, severity, component, event_name, details_json) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                "2026-09-02T10:00:00Z",
                "INFO",
                "admin",
                "admin_spotify_operation_completed",
                historical_json,
            ),
        )
        event_id = cursor.lastrowid

    restarted = DiagnosticEventStore(diagnostics.path)
    restarted.initialize()
    if export:
        events, truncated = restarted.list_events_for_export_with_truncation(limit=10_000)
        assert truncated is False
    else:
        events = restarted.list_events()

    assert len(events) == 1
    assert events[0].event_id == event_id
    assert events[0].occurred_at == NOW
    assert events[0].details == details
    with sqlite3.connect(diagnostics.path) as connection:
        assert connection.execute(
            "SELECT details_json FROM diagnostic_events WHERE event_id = ?", (event_id,)
        ).fetchone() == (historical_json,)


def test_clear_history_preserves_other_tables_and_retention(tmp_path: Path) -> None:
    operational, diagnostics = _stores(tmp_path, max_events=2)
    with sqlite3.connect(diagnostics.path) as connection:
        connection.execute("CREATE TABLE unrelated_fixture (value TEXT NOT NULL)")
        connection.execute("INSERT INTO unrelated_fixture VALUES ('untouched')")
    first = diagnostics.record(
        occurred_at=NOW,
        severity=DiagnosticSeverity.INFO,
        component="engine",
        event_name="cycle_completed",
    )
    assert diagnostics.clear_history() == 1
    assert diagnostics.list_events() == ()
    assert diagnostics.clear_history() == 0
    assert operational.format_version() == DATABASE_FORMAT_VERSION
    with sqlite3.connect(diagnostics.path) as connection:
        assert connection.execute("SELECT value FROM unrelated_fixture").fetchall() == [
            ("untouched",)
        ]
    for seconds in range(3):
        event_id = diagnostics.record(
            occurred_at=NOW + timedelta(seconds=seconds),
            severity=DiagnosticSeverity.INFO,
            component="engine",
            event_name="cycle_completed",
        )
        assert event_id > first
    assert len(diagnostics.list_events()) == 2


def test_clear_history_rolls_back_on_delete_failure(tmp_path: Path) -> None:
    _, diagnostics = _stores(tmp_path)
    diagnostics.record(
        occurred_at=NOW,
        severity=DiagnosticSeverity.INFO,
        component="engine",
        event_name="cycle_completed",
    )
    before = diagnostics.list_events()
    with sqlite3.connect(diagnostics.path) as connection:
        connection.execute(
            "CREATE TRIGGER reject_clear BEFORE DELETE ON diagnostic_events "
            "BEGIN SELECT RAISE(ABORT, 'fixture'); END"
        )
    with pytest.raises(PersistenceError, match="clear diagnostic history failed"):
        diagnostics.clear_history()
    assert diagnostics.list_events() == before


def test_clear_history_serializes_with_concurrent_writer(tmp_path: Path) -> None:
    _, diagnostics = _stores(tmp_path)
    diagnostics.record(
        occurred_at=NOW,
        severity=DiagnosticSeverity.INFO,
        component="engine",
        event_name="before_clear",
    )
    started = threading.Event()
    results: list[int] = []

    def clear() -> None:
        started.set()
        results.append(diagnostics.clear_history())

    with sqlite3.connect(diagnostics.path) as writer:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute(
            "INSERT INTO diagnostic_events "
            "(occurred_at, severity, component, event_name, details_json) "
            "VALUES (?, ?, ?, ?, ?)",
            (NOW.isoformat(timespec="microseconds"), "INFO", "engine", "concurrent", "{}"),
        )
        thread = threading.Thread(target=clear)
        thread.start()
        assert started.wait(timeout=2)
        writer.commit()
    thread.join(timeout=6)
    assert not thread.is_alive()
    assert results == [2]
    diagnostics.record(
        occurred_at=NOW + timedelta(seconds=1),
        severity=DiagnosticSeverity.INFO,
        component="engine",
        event_name="after_clear",
    )
    assert [event.event_name for event in diagnostics.list_events()] == ["after_clear"]
