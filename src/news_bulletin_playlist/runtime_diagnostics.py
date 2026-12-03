"""Concise stdout logging backed by the bounded durable diagnostic event store."""

from __future__ import annotations

import logging
import sqlite3
import sys
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime

from news_bulletin_playlist.diagnostics import (
    DiagnosticEventStore,
    DiagnosticSeverity,
    DiagnosticValue,
    _format_timestamp,
    _identifier,
    _normalize_details,
    _optional_identifier,
)
from news_bulletin_playlist.persistence import PersistenceError

_LOGGER_NAME = "news_bulletin_playlist"
_HANDLER_MARKER = "_news_bulletin_operational_handler"
_CURRENT_CYCLE_ID: ContextVar[str | None] = ContextVar("diagnostic_cycle_id", default=None)


def _utc_converter(timestamp: float | None) -> time.struct_time:
    return time.gmtime(timestamp)


class _UtcFormatter(logging.Formatter):
    converter = staticmethod(_utc_converter)


def configure_operational_logging() -> logging.Logger:
    """Return the one process logger used for concise production operational output."""
    logger = logging.getLogger(_LOGGER_NAME)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if not any(getattr(handler, _HANDLER_MARKER, False) for handler in logger.handlers):
        handler = logging.StreamHandler(sys.stdout)
        setattr(handler, _HANDLER_MARKER, True)
        handler.setFormatter(
            _UtcFormatter(
                fmt="%(asctime)sZ level=%(levelname)s %(message)s",
                datefmt="%Y-%m-%dT%H:%M:%S",
            )
        )
        logger.addHandler(handler)
    return logger


def cycle_id_for(value: datetime) -> str:
    """Create a stable, non-secret cycle correlation id from a UTC timestamp."""
    observed = _as_utc(value)
    return f"cycle-{observed.strftime('%Y%m%dT%H%M%S%fZ')}"


@contextmanager
def diagnostic_cycle(cycle_id: str) -> Iterator[None]:
    """Correlate nested operational events with one engine cycle."""
    token = _CURRENT_CYCLE_ID.set(cycle_id)
    try:
        yield
    finally:
        _CURRENT_CYCLE_ID.reset(token)


class OperationalDiagnostics:
    """Emit one sanitized operational event to stdout and, when available, SQLite."""

    def __init__(
        self,
        store: DiagnosticEventStore | None,
        *,
        logger: logging.Logger | None = None,
    ) -> None:
        self.store = store
        self.logger = configure_operational_logging() if logger is None else logger

    def emit(
        self,
        *,
        occurred_at: datetime,
        severity: DiagnosticSeverity,
        component: str,
        event_name: str,
        cycle_id: str | None = None,
        source_id: str | None = None,
        playlist_id: str | None = None,
        details: Mapping[str, DiagnosticValue] | None = None,
    ) -> bool:
        """Persist first, then log only the same allow-listed fields.

        Return True on successful emission (including stdout-only mode), or False
        when validation or persistence fails.

        Observability must never make the engine unavailable. Persistence or validation
        failures therefore degrade to one fixed, non-secret logger event instead of
        propagating arbitrary exception text.
        """
        effective_cycle_id = cycle_id if cycle_id is not None else _CURRENT_CYCLE_ID.get()
        try:
            # The stdout-only fallback must enforce the same identifier and
            # detail restrictions as SQLite, including its safe log labels.
            _format_timestamp(occurred_at)
            safe_component = _identifier(component, "component", max_length=64)
            safe_event_name = _identifier(event_name, "event_name", max_length=96)
            safe_cycle_id = _optional_identifier(effective_cycle_id, "cycle_id", max_length=128)
            safe_source_id = _optional_identifier(source_id, "source_id", max_length=128)
            safe_playlist_id = _optional_identifier(playlist_id, "playlist_id", max_length=128)
            normalized_details = _normalize_details(dict(details or {}))
            if self.store is not None:
                self.store.record(
                    occurred_at=occurred_at,
                    severity=severity,
                    component=safe_component,
                    event_name=safe_event_name,
                    cycle_id=safe_cycle_id,
                    source_id=safe_source_id,
                    playlist_id=safe_playlist_id,
                    details=normalized_details,
                )
        except PersistenceError, ValueError, sqlite3.Error:
            self.logger.error("event=diagnostic_persistence_failed component=diagnostics")
            return False

        fields = [
            f"event={safe_event_name}",
            f"component={safe_component}",
        ]
        if safe_cycle_id is not None:
            fields.append(f"cycle={safe_cycle_id}")
        if safe_source_id is not None:
            fields.append(f"source={safe_source_id}")
        if safe_playlist_id is not None:
            fields.append(f"playlist={safe_playlist_id}")
        for key in sorted(normalized_details):
            if key == "public_response_body_b64":
                fields.append("public_response_body=<captured>")
            else:
                fields.append(f"{key}={_render_value(normalized_details[key])}")

        message = " ".join(fields)
        if severity is DiagnosticSeverity.ERROR:
            self.logger.error(message)
        elif severity is DiagnosticSeverity.WARNING:
            self.logger.warning(message)
        else:
            self.logger.info(message)
        return True


def _render_value(value: DiagnosticValue) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("operational diagnostic timestamps must be timezone-aware")
    return value.astimezone(UTC)


def emit_catalogue_null_slots(
    diagnostics: OperationalDiagnostics | None,
    *,
    occurred_at: datetime,
    source_id: str,
    null_item_count: int,
) -> None:
    """Describe tolerated unknown slots without any neighboring provider content."""
    if diagnostics is not None and null_item_count:
        diagnostics.emit(
            occurred_at=occurred_at,
            severity=DiagnosticSeverity.WARNING,
            component="catalogue",
            event_name="source_catalogue_null_slots_observed",
            source_id=source_id,
            details={
                "null_item_count": null_item_count,
                "catalogue_complete": False,
                "coverage_proven": False,
            },
        )
