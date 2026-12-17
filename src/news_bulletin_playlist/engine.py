"""Authoritative Spotify-first engine.

The public Spotify surface is only a change detector. Official Spotify Web API show catalogues
are the episode authority, and persisted Spotify episode IDs/URIs are the runtime identity.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Protocol

from news_bulletin_playlist.desired_state import DesiredPlaylistState, DurationEligibilityDecision
from news_bulletin_playlist.models import (
    EngineConfig,
    PlaylistDefinition,
    PlaylistId,
    PublicReleaseMode,
    SourceDefinition,
    SourceId,
    TemporalStrategy,
)
from news_bulletin_playlist.partial_reconciliation import (
    clear_partial_add_intent,
    reconcile_partial_additions,
)
from news_bulletin_playlist.persistence import PersistenceError, PlaylistOverflow, SQLiteStore
from news_bulletin_playlist.reconciliation import (
    MutationOutcome,
    PlaylistReconciliationResult,
    ReconciliationEvidence,
    SpotifyPlaylistClient,
    SpotifyReconciliationError,
    reconcile_spotify_playlist,
)
from news_bulletin_playlist.runtime_diagnostics import emit_catalogue_null_slots
from news_bulletin_playlist.snapshot_pending import PendingSnapshotJournal
from news_bulletin_playlist.spotify.auth import SpotifyAuthError
from news_bulletin_playlist.spotify.client import (
    SpotifyApiError,
    SpotifyClient,
    SpotifyTransportError,
)
from news_bulletin_playlist.spotify.first_catalogue import (
    DEFAULT_MAX_PAGES,
    CatalogueResponseError,
    CatalogueSnapshot,
    SpotifyCatalogueClient,
    fetch_source_catalogue,
)
from news_bulletin_playlist.spotify.first_desired import (
    SpotifyFirstDesiredBuild,
    build_spotify_first_desired_state,
    desired_fingerprint,
)
from news_bulletin_playlist.spotify.first_models import (
    RefreshReason,
    SpotifyFirstEpisode,
    TimestampSource,
    as_utc,
)
from news_bulletin_playlist.spotify.first_persistence import SpotifyFirstJournal
from news_bulletin_playlist.spotify.public_detector import (
    PublicDetector,
    PublicDetectorCycleSummary,
    PublicDetectorJournal,
    PublicDetectorState,
    normalized_revision_title,
    spotify_show_id,
)
from news_bulletin_playlist.spotify.public_release import (
    PublicReleaseEvidence,
    PublicReleaseOutcome,
)
from news_bulletin_playlist.spotify.uris import is_spotify_episode_uri
from news_bulletin_playlist.spotify_backoff import (
    ProviderAuthorizationSession,
    SpotifyBackoffAuthProvider,
    SpotifyRateLimitBackoffActive,
    SpotifyRateLimitGuardAuth,
    SpotifyRateLimitGuardClient,
    SpotifyRateLimitJournal,
    SpotifyRateLimitStateUnavailable,
    SpotifyRateLimitSuppressed,
)
from news_bulletin_playlist.spotify_metrics import SpotifyRequestMetrics

DEFAULT_ENGINE_INTERVAL = timedelta(minutes=10)
DEFAULT_SOURCE_INACTIVITY = timedelta(hours=24)
DEFAULT_DEGRADED_SOURCE_AUDIT = timedelta(minutes=30)
DEFAULT_DESTINATION_AUDIT = timedelta(hours=6)
DEFAULT_DEGRADED_DESTINATION_AUDIT = timedelta(minutes=30)
SPOTIFY_FIRST_STATE_RETENTION = timedelta(days=30)

_DESTINATION_VERIFICATION_EXACT = "exact"
_DESTINATION_VERIFICATION_DEGRADED = "degraded"

# Each scheduler worker retains its own cooperative stop event while draining.
_SCHEDULER_CYCLE_STOP: ContextVar[tuple[threading.Event, ...]] = ContextVar(
    "scheduler_cycle_stop", default=()
)


def scheduler_stop_requested() -> bool:
    """Whether this scheduler generation or its owning process is stopping."""
    return any(event.is_set() for event in _SCHEDULER_CYCLE_STOP.get())


def _abort_partial_write_if_stopping() -> None:
    if scheduler_stop_requested():
        raise SpotifyReconciliationError(
            "scheduler stopping before write; Spotify destination preserved"
        )


class SpotifyAuthProvider(SpotifyBackoffAuthProvider, Protocol):
    def acquire_provider_session(
        self,
        *,
        now: datetime | None = None,
    ) -> ProviderAuthorizationSession: ...

    def authorization_context(self) -> str | None: ...


class SpotifyEngineClient(
    SpotifyCatalogueClient,
    SpotifyPlaylistClient,
    Protocol,
):
    pass


class EngineCycleRunner(Protocol):
    def run_cycle(self) -> EngineCycleResult: ...


SpotifyClientFactory = Callable[[str], SpotifyEngineClient]
Clock = Callable[[], datetime]
PlaylistMutationGuard = Callable[
    [PlaylistDefinition],
    AbstractContextManager[None],
]


class EngineCycleAlreadyRunning(RuntimeError):
    """Raised when a second engine cycle overlaps the current cycle."""


@dataclass(frozen=True, slots=True)
class TemporalRefreshMetrics:
    """Final refresh snapshot counts, before journal reuse of older public evidence."""

    temporal_strategy: TemporalStrategy
    temporal_supporting_rows: int
    temporal_conflicts: int
    timestamp_title_count: int
    timestamp_public_count: int
    timestamp_first_seen_count: int
    public_release_accepted_count: int
    public_release_rejected_future_count: int
    public_release_catalogue_conflict_count: int
    public_release_invalid_count: int
    public_release_identity_mismatch_count: int
    public_release_shadowed_count: int
    public_release_mode: PublicReleaseMode = PublicReleaseMode.INSTANT
    public_release_disabled_count: int = 0

    @classmethod
    def from_snapshot(cls, snapshot: CatalogueSnapshot) -> TemporalRefreshMetrics:
        counts = dict(snapshot.public_release_counts)
        return cls(
            snapshot.temporal_strategy,
            snapshot.temporal_supporting_rows,
            snapshot.temporal_conflicts,
            sum(e.timestamp_source is TimestampSource.TITLE for e in snapshot.episodes),
            sum(
                e.timestamp_source is TimestampSource.SPOTIFY_PUBLIC_RELEASE
                for e in snapshot.episodes
            ),
            sum(e.timestamp_source is TimestampSource.FIRST_SEEN for e in snapshot.episodes),
            counts.get(PublicReleaseOutcome.ACCEPTED, 0),
            counts.get(PublicReleaseOutcome.FUTURE, 0),
            counts.get(PublicReleaseOutcome.CATALOGUE_CONFLICT, 0),
            counts.get(PublicReleaseOutcome.INVALID, 0),
            counts.get(PublicReleaseOutcome.IDENTITY_MISMATCH, 0),
            counts.get(PublicReleaseOutcome.SHADOWED, 0),
            snapshot.public_release_mode,
            counts.get(PublicReleaseOutcome.DISABLED, 0),
        )


@dataclass(frozen=True, slots=True)
class SourceCycleOutcome:
    source_id: SourceId
    ok: bool
    episode_count: int
    refreshed: bool
    refresh_reason: str | None
    api_request_count: int
    last_detector_success_at: datetime | None
    last_catalogue_refresh_at: datetime | None
    detector_ok: bool
    detector_changed: bool
    detector_false_negative: bool = False
    parser_fallback_count: int = 0
    filter_rejected_count: int = 0
    removed_count: int = 0
    error: str | None = None
    temporal_metrics: TemporalRefreshMetrics | None = None
    null_item_count: int = 0
    partial_episode_ids: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class PlaylistCycleOutcome:
    playlist_id: PlaylistId
    ok: bool
    desired_count: int
    applied_count: int | None
    wrote: bool | None
    last_success_at: datetime | None
    error: str | None = None
    duration_decisions: tuple[DurationEligibilityDecision, ...] = ()
    duration_unavailable_count: int = 0
    request_item_count: int | None = None
    request_payload_bytes: int | None = None
    valid_uri_count: int | None = None
    invalid_uri_count: int | None = None
    duplicate_count: int | None = None
    desired_fingerprint: str | None = None
    local_skip: bool = False
    stale_escalation: bool = False
    write_outcome: str | None = None
    pending_snapshot_created: str | None = None
    pending_snapshot_resolution: str | None = None
    unavailable_media_count: int = 0
    unavailable_media_phase: str | None = None
    destination_verification_kind: str | None = None
    blocked_source_ids: tuple[SourceId, ...] = ()
    block_reason: str | None = None
    partial_added_count: int = 0
    overflow: PlaylistOverflow | None = None
    overflow_observed_count: int | None = None
    overflow_cleared: bool = False
    overflow_status_unavailable: bool = False


@dataclass(slots=True)
class _PhysicalPlaylistObservation:
    last_count: int | None = None
    overflow_count: int | None = None

    def record(self, count: int) -> None:
        self.last_count = count
        if count > 100:
            self.overflow_count = count


def _overflow_cleanup_state(outcome: PlaylistCycleOutcome) -> str:
    if not outcome.ok:
        return "blocked"
    return "attempted" if outcome.wrote else "pending"


def _with_playlist_overflow(
    store: SQLiteStore,
    outcome: PlaylistCycleOutcome,
    playlist: PlaylistDefinition,
    observation: _PhysicalPlaylistObservation,
    *,
    now: datetime,
) -> PlaylistCycleOutcome:
    cleanup_state = _overflow_cleanup_state(outcome)
    unavailable = False
    try:
        overflow = store.update_playlist_overflow(
            playlist.id,
            destination_id=playlist.destination.external_id,
            count=observation.last_count,
            observed_at=now,
            cleanup_state=cleanup_state,
        )
    except PersistenceError:
        # Feedback must never turn a verified provider operation into a retry.
        unavailable = True
        overflow = (
            PlaylistOverflow(
                playlist.destination.external_id, observation.last_count, now, cleanup_state
            )
            if observation.last_count is not None and observation.last_count > 100
            else None
        )
    if overflow is not None and not outcome.ok:
        overflow = replace(overflow, cleanup_state="blocked")
    return replace(
        outcome,
        overflow=overflow,
        overflow_observed_count=observation.overflow_count,
        overflow_cleared=(
            observation.overflow_count is not None
            and observation.last_count is not None
            and observation.last_count <= 100
            and overflow is None
            and not unavailable
        ),
        overflow_status_unavailable=unavailable,
    )


@dataclass(frozen=True, slots=True)
class EngineCycleResult:
    started_at: datetime
    finished_at: datetime
    ok: bool
    sources: tuple[SourceCycleOutcome, ...]
    playlists: tuple[PlaylistCycleOutcome, ...]
    error: str | None = None
    configuration_changed: bool = False


@dataclass(frozen=True, slots=True)
class OperationalStatusSnapshot:
    configured: bool
    running: bool
    next_run_at: datetime | None
    last_cycle: EngineCycleResult | None


class OperationalStatus:
    """Thread-safe status shared by the scheduler and read-only HTTP surfaces."""

    def __init__(self, *, configured: bool) -> None:
        self._configured = configured
        self._running = False
        self._next_run_at: datetime | None = None
        self._last_cycle: EngineCycleResult | None = None
        self._lock = threading.Lock()

    def begin_cycle(self) -> None:
        with self._lock:
            self._running = True
            self._next_run_at = None

    def finish_cycle(
        self,
        result: EngineCycleResult,
        *,
        next_run_at: datetime | None,
    ) -> None:
        with self._lock:
            self._running = False
            self._last_cycle = result
            self._next_run_at = next_run_at

    def set_next_run(self, value: datetime | None) -> None:
        with self._lock:
            self._next_run_at = value

    def snapshot(self) -> OperationalStatusSnapshot:
        with self._lock:
            return OperationalStatusSnapshot(
                configured=self._configured,
                running=self._running,
                next_run_at=self._next_run_at,
                last_cycle=self._last_cycle,
            )


class EngineRunner:
    """Execute one complete Spotify-first source/destination cycle."""

    def __init__(
        self,
        config: EngineConfig,
        store: SQLiteStore,
        auth: SpotifyAuthProvider,
        public_detector: PublicDetector,
        detector_journal: PublicDetectorJournal,
        first_journal: SpotifyFirstJournal,
        *,
        client_factory: SpotifyClientFactory | None = None,
        clock: Clock | None = None,
        playlist_mutation_guard: PlaylistMutationGuard | None = None,
        request_metrics: SpotifyRequestMetrics | None = None,
        source_inactivity: timedelta = DEFAULT_SOURCE_INACTIVITY,
        degraded_source_audit: timedelta = DEFAULT_DEGRADED_SOURCE_AUDIT,
        destination_audit: timedelta = DEFAULT_DESTINATION_AUDIT,
        degraded_destination_audit: timedelta = DEFAULT_DEGRADED_DESTINATION_AUDIT,
        max_catalogue_pages: int = DEFAULT_MAX_PAGES,
    ) -> None:
        if source_inactivity <= timedelta(0):
            raise ValueError("source inactivity threshold must be positive")
        if degraded_source_audit <= timedelta(0):
            raise ValueError("degraded source audit threshold must be positive")
        if destination_audit <= timedelta(0):
            raise ValueError("destination audit threshold must be positive")
        if degraded_destination_audit <= timedelta(0):
            raise ValueError("degraded destination audit threshold must be positive")
        if degraded_destination_audit > destination_audit:
            raise ValueError("degraded destination audit must not exceed exact destination audit")
        if max_catalogue_pages <= 0:
            raise ValueError("max catalogue pages must be positive")

        self.config = config
        self.store = store
        self.raw_auth = auth
        self.public_detector = public_detector
        self.detector_journal = detector_journal
        self.first_journal = first_journal
        self.clock = clock or _utc_now
        self.playlist_mutation_guard = playlist_mutation_guard
        self.source_inactivity = source_inactivity
        self.degraded_source_audit = degraded_source_audit
        self.destination_audit = destination_audit
        self.degraded_destination_audit = degraded_destination_audit
        self.max_catalogue_pages = max_catalogue_pages
        self.rate_limit_journal = SpotifyRateLimitJournal(store)
        self.auth = SpotifyRateLimitGuardAuth(
            auth,
            self.rate_limit_journal,
            clock=self.clock,
        )
        self.request_metrics = request_metrics or SpotifyRequestMetrics(store.path)
        self.request_metrics.initialize()

        base_factory = client_factory or partial(
            _spotify_client,
            metrics=self.request_metrics,
        )

        def guarded_factory(access_token: str) -> SpotifyEngineClient:
            return SpotifyRateLimitGuardClient(
                base_factory(access_token),
                self.rate_limit_journal,
                clock=self.clock,
            )

        self.client_factory = guarded_factory
        self._cycle_lock = threading.Lock()

    def run_cycle(self) -> EngineCycleResult:
        if not self._cycle_lock.acquire(blocking=False):
            raise EngineCycleAlreadyRunning("engine cycle is already running")
        try:
            return self._run_cycle()
        finally:
            self._cycle_lock.release()

    def _run_cycle(self) -> EngineCycleResult:
        started_at = as_utc(self.clock())
        required = _required_sources(self.config)
        detector = self.public_detector.observe_sources(
            required,
            observed_at=started_at,
        )
        refresh_plan = self._refresh_plan(
            detector,
            now=started_at,
        )

        session: ProviderAuthorizationSession | None = None
        client: SpotifyEngineClient | None = None
        source_outcomes: dict[SourceId, SourceCycleOutcome] = {}

        if refresh_plan:
            try:
                session = self.auth.acquire_provider_session(now=started_at)
                client = self.client_factory(session.access_token)
            except (
                SpotifyAuthError,
                PersistenceError,
                SpotifyRateLimitBackoffActive,
                SpotifyRateLimitStateUnavailable,
            ) as exc:
                source_outcomes.update(
                    self._source_authorization_failure(
                        required,
                        refresh_plan,
                        detector,
                        exc,
                    )
                )
            else:
                for source_id, reason in refresh_plan:
                    source = next(source for source in required if source.id == source_id)
                    source_outcomes[source.id] = self._refresh_source(
                        source,
                        reason,
                        detector,
                        client,
                        now=started_at,
                    )

        for source in required:
            if source.id not in source_outcomes:
                source_outcomes[source.id] = self._unchanged_source_outcome(
                    source.id,
                    detector,
                    now=started_at,
                )

        playlist_outcomes: list[PlaylistCycleOutcome] = []
        physical: dict[PlaylistId, tuple[PlaylistDefinition, _PhysicalPlaylistObservation]] = {}
        episodes = self.first_journal.list_episodes()
        sources = {source.id: source for source in self.config.sources}

        for playlist in self.config.playlists:
            if not playlist.enabled:
                continue
            observation = _PhysicalPlaylistObservation()
            physical[playlist.id] = (playlist, observation)

            if not self._playlist_sources_ready(playlist, now=started_at):
                partial_evidence = self._partial_catalogue_evidence(
                    playlist, source_outcomes, now=started_at
                )
                if partial_evidence is not None:
                    if session is None or client is None:
                        try:
                            session = self.auth.acquire_provider_session(now=started_at)
                            client = self.client_factory(session.access_token)
                        except (
                            SpotifyAuthError,
                            PersistenceError,
                            SpotifyRateLimitBackoffActive,
                            SpotifyRateLimitStateUnavailable,
                        ):
                            partial_evidence = None
                    if partial_evidence is not None and session is not None and client is not None:
                        partial_outcome = self._partial_reconcile_playlist(
                            playlist,
                            partial_evidence,
                            episodes,
                            sources,
                            client,
                            session,
                            now=started_at,
                            observe_count=observation.record,
                        )
                        if partial_outcome is not None:
                            playlist_outcomes.append(partial_outcome)
                            continue
                blocked_sources = self._playlist_blocking_source_ids(playlist, now=started_at)
                null_observed = any(
                    source_outcomes[source_id].null_item_count > 0
                    for source_id in blocked_sources
                    if source_id in source_outcomes
                )
                playlist_outcomes.append(
                    self._preserved_playlist_outcome(
                        playlist,
                        "destination preserved: assigned source unavailable or coverage unproven",
                        now=started_at,
                        blocked_source_ids=blocked_sources,
                        block_reason=(
                            "coverage_unproven_null_slot"
                            if null_observed
                            else "source_unavailable_or_coverage_unproven"
                        ),
                    )
                )
                continue

            build = build_spotify_first_desired_state(
                playlist,
                episodes,
                sources=sources,
                now=started_at,
            )
            desired = build.desired
            fingerprint = desired_fingerprint(desired.uris)

            destination_verification_kind = self._destination_skip_evidence(
                playlist,
                fingerprint,
                now=started_at,
            )
            if destination_verification_kind is not None:
                self.store.record_playlist_state(
                    playlist.id,
                    started_at=started_at,
                    finished_at=started_at,
                    ok=True,
                )
                state = self.store.get_playlist_state(playlist.id)
                playlist_outcomes.append(
                    self._playlist_outcome(
                        playlist,
                        build,
                        ok=True,
                        applied_count=len(desired.items),
                        wrote=False,
                        last_success_at=None if state is None else state.last_success_at,
                        fingerprint=fingerprint,
                        local_skip=True,
                        write_outcome="skipped",
                        destination_verification_kind=destination_verification_kind,
                    )
                )
                continue

            if session is None or client is None:
                try:
                    session = self.auth.acquire_provider_session(now=started_at)
                    client = self.client_factory(session.access_token)
                except (
                    SpotifyAuthError,
                    PersistenceError,
                    SpotifyRateLimitBackoffActive,
                    SpotifyRateLimitStateUnavailable,
                ) as exc:
                    playlist_outcomes.append(
                        self._preserved_playlist_outcome(
                            playlist,
                            _safe_error(exc),
                            build=build,
                            fingerprint=fingerprint,
                            now=started_at,
                        )
                    )
                    continue

            outcome = self._reconcile_playlist(
                playlist,
                build,
                fingerprint,
                client,
                session,
                now=started_at,
                observe_count=observation.record,
            )
            playlist_outcomes.append(outcome)
            if outcome.stale_escalation or not outcome.ok:
                episodes = self.first_journal.list_episodes()

        playlist_outcomes = [
            _with_playlist_overflow(
                self.store, outcome, *physical[outcome.playlist_id], now=started_at
            )
            for outcome in playlist_outcomes
        ]
        with suppress(PersistenceError):
            self.first_journal.prune(before=started_at - SPOTIFY_FIRST_STATE_RETENTION)
        with suppress(PersistenceError):
            self.first_journal.prune_history(now=started_at)

        ordered_sources = tuple(source_outcomes[source.id] for source in required)
        ok = all(source.ok for source in ordered_sources) and all(
            playlist.ok for playlist in playlist_outcomes
        )
        finished_at = as_utc(self.clock())
        return EngineCycleResult(
            started_at=started_at,
            finished_at=finished_at,
            ok=ok,
            sources=ordered_sources,
            playlists=tuple(playlist_outcomes),
            error=None if ok else "cycle completed with preserved or degraded work",
        )

    def _refresh_plan(
        self,
        detector: PublicDetectorCycleSummary,
        *,
        now: datetime,
    ) -> tuple[tuple[SourceId, RefreshReason], ...]:
        changed = set(detector.changed_source_ids)
        degraded_changed = set(detector.degraded_change_source_ids)
        plan: list[tuple[SourceId, RefreshReason]] = []
        for source in _required_sources(self.config):
            local = self.first_journal.get_source_state(source.id)
            public = self.detector_journal.get(source.id, spotify_show_id(source))
            if local is None or local.spotify_show_id != spotify_show_id(source):
                plan.append((source.id, RefreshReason.BOOTSTRAP))
                continue
            if source.id in changed:
                plan.append((source.id, RefreshReason.CHANGE))
                continue
            if source.id in degraded_changed:
                plan.append((source.id, RefreshReason.CHANGE))
                continue
            if (
                public is not None
                and public.last_change_at is not None
                and public.last_change_at > local.last_refresh_at
            ):
                plan.append((source.id, RefreshReason.CHANGE))
                continue
            if (
                public is not None
                and public.revision_due(now=now)
                and self.public_detector.mark_revision_attempt(
                    source.id, spotify_show_id(source), attempted_at=now
                )
            ):
                plan.append((source.id, RefreshReason.CHANGE))
                continue
            if (
                public is not None
                and public.degraded_audit_due(
                    now=now,
                    interval=self.degraded_source_audit,
                    fallback_anchor=local.last_refresh_at,
                )
                and self.public_detector.mark_degraded_audit_attempt(
                    source.id,
                    spotify_show_id(source),
                    attempted_at=now,
                )
            ):
                plan.append((source.id, RefreshReason.INACTIVITY_AUDIT))
                continue
            due = (
                public.audit_due(now=now, inactivity=self.source_inactivity)
                if public is not None
                else now - local.last_refresh_at >= self.source_inactivity
            )
            if due:
                plan.append((source.id, RefreshReason.INACTIVITY_AUDIT))
        return tuple(plan)

    def _apply_source_catalogue_refresh(
        self,
        source: SourceDefinition,
        snapshot: CatalogueSnapshot,
        *,
        now: datetime,
        reason: RefreshReason,
        detector_episode_id: str | None,
        cutoff: datetime,
        public: PublicDetectorState | None = None,
    ) -> int:
        """Persist source data and trust atomically, then mark its catalogue refresh."""
        if snapshot.null_item_count:
            emit_catalogue_null_slots(
                self.rate_limit_journal.diagnostics,
                occurred_at=now,
                source_id=str(source.id),
                null_item_count=snapshot.null_item_count,
            )
        counts = self.first_journal.apply_source_refresh(
            source,
            snapshot,
            refreshed_at=now,
            reason=reason,
            detector_episode_id=detector_episode_id,
            coverage_cutoff_at=cutoff,
            reuse_public_release_history=source.public_release_mode
            is not PublicReleaseMode.DISABLED,
        )
        self.detector_journal.mark_catalogue_refresh(
            source.id,
            spotify_show_id(source),
            refreshed_at=now,
        )
        if (
            public is not None
            and public.revision_pending_at is not None
            and not public.consecutive_detector_failures
            and snapshot.coverage_proven
            and any(
                episode.spotify_episode_id == public.last_episode_id
                and normalized_revision_title(episode.title)
                == normalized_revision_title(public.last_episode_title)
                for episode in snapshot.episodes
            )
        ):
            self.detector_journal.acknowledge_revision(public)
        return counts.removed

    def _refresh_source(
        self,
        source: SourceDefinition,
        reason: RefreshReason,
        detector: PublicDetectorCycleSummary,
        client: SpotifyEngineClient,
        *,
        now: datetime,
    ) -> SourceCycleOutcome:
        cutoff = now - timedelta(hours=_max_retention(self.config, source.id))
        public = self.detector_journal.get(source.id, spotify_show_id(source))
        try:
            snapshot = fetch_source_catalogue(
                client,
                source,
                now=now,
                cutoff=cutoff,
                max_pages=self.max_catalogue_pages,
                public_release_evidence=PublicReleaseEvidence.from_state(public),
            )
            removed = self._apply_source_catalogue_refresh(
                source,
                snapshot,
                now=now,
                reason=reason,
                detector_episode_id=None if public is None else public.last_episode_id,
                cutoff=cutoff,
                public=public,
            )
            false_negative = _possible_false_negative(
                reason,
                None if public is None else public.last_episode_id,
                snapshot.api_latest_id,
            )
            return SourceCycleOutcome(
                source_id=source.id,
                ok=snapshot.coverage_proven,
                episode_count=len(snapshot.episodes),
                refreshed=True,
                refresh_reason=reason.value,
                api_request_count=snapshot.request_count,
                last_detector_success_at=(
                    None if public is None else public.last_detector_success_at
                ),
                last_catalogue_refresh_at=now,
                detector_ok=_detector_ok(public, now),
                detector_changed=source.id in detector.changed_source_ids,
                detector_false_negative=false_negative,
                parser_fallback_count=snapshot.parser_fallback_count,
                filter_rejected_count=snapshot.filter_rejected_count,
                removed_count=removed,
                temporal_metrics=TemporalRefreshMetrics.from_snapshot(snapshot),
                null_item_count=snapshot.null_item_count,
                partial_episode_ids=frozenset(
                    episode.spotify_episode_id for episode in snapshot.episodes
                ),
                error=(
                    None
                    if snapshot.coverage_proven
                    else (
                        "coverage_unproven_null_slot"
                        if snapshot.null_item_count
                        else "official Spotify catalogue did not prove retention-window coverage"
                    )
                ),
            )
        except (
            CatalogueResponseError,
            SpotifyApiError,
            SpotifyTransportError,
            SpotifyRateLimitSuppressed,
            PersistenceError,
            ValueError,
        ) as exc:
            state = self.first_journal.get_source_state(source.id)
            return SourceCycleOutcome(
                source_id=source.id,
                ok=state is not None and state.coverage_proven,
                episode_count=len(self.first_journal.list_episodes(source_ids=(source.id,))),
                refreshed=False,
                refresh_reason=reason.value,
                api_request_count=0,
                last_detector_success_at=(
                    None if public is None else public.last_detector_success_at
                ),
                last_catalogue_refresh_at=None if state is None else state.last_refresh_at,
                detector_ok=_detector_ok(public, now),
                detector_changed=source.id in detector.changed_source_ids,
                error=_safe_error(exc),
            )

    def _unchanged_source_outcome(
        self,
        source_id: SourceId,
        detector: PublicDetectorCycleSummary,
        *,
        now: datetime,
    ) -> SourceCycleOutcome:
        source = next(source for source in _required_sources(self.config) if source.id == source_id)
        public = self.detector_journal.get(source.id, spotify_show_id(source))
        state = self.first_journal.get_source_state(source_id)
        episodes = self.first_journal.list_episodes(source_ids=(source_id,))
        return SourceCycleOutcome(
            source_id=source_id,
            ok=state is not None and state.coverage_proven,
            episode_count=len(episodes),
            refreshed=False,
            refresh_reason=None,
            api_request_count=0,
            last_detector_success_at=(None if public is None else public.last_detector_success_at),
            last_catalogue_refresh_at=None if state is None else state.last_refresh_at,
            detector_ok=_detector_ok(public, now),
            detector_changed=source_id in detector.changed_source_ids,
            error=(
                "Spotify-first source has no persisted catalogue"
                if state is None
                else (
                    "official Spotify catalogue coverage remains unproven"
                    if not state.coverage_proven
                    else None
                )
            ),
        )

    def _source_authorization_failure(
        self,
        required: tuple[SourceDefinition, ...],
        plan: tuple[tuple[SourceId, RefreshReason], ...],
        detector: PublicDetectorCycleSummary,
        exc: Exception,
    ) -> dict[SourceId, SourceCycleOutcome]:
        planned = dict(plan)
        outcomes: dict[SourceId, SourceCycleOutcome] = {}
        now = as_utc(self.clock())
        for source in required:
            reason = planned.get(source.id)
            if reason is None:
                continue
            state = self.first_journal.get_source_state(source.id)
            public = self.detector_journal.get(source.id, spotify_show_id(source))
            outcomes[source.id] = SourceCycleOutcome(
                source_id=source.id,
                ok=state is not None and state.coverage_proven,
                episode_count=len(self.first_journal.list_episodes(source_ids=(source.id,))),
                refreshed=False,
                refresh_reason=reason.value,
                api_request_count=0,
                last_detector_success_at=(
                    None if public is None else public.last_detector_success_at
                ),
                last_catalogue_refresh_at=None if state is None else state.last_refresh_at,
                detector_ok=_detector_ok(public, now),
                detector_changed=source.id in detector.changed_source_ids,
                error=_safe_error(exc),
            )
        return outcomes

    def _playlist_blocking_source_ids(
        self,
        playlist: PlaylistDefinition,
        *,
        now: datetime,
    ) -> tuple[SourceId, ...]:
        """Return assigned sources that cannot prove the destination safe to reconcile."""
        cutoff = now - timedelta(hours=playlist.retention_hours)
        sources = {source.id: source for source in self.config.sources}
        blocked: list[SourceId] = []
        for source_id in playlist.source_selection.explicit:
            source = sources.get(source_id)
            if source is None or not source.enabled:
                blocked.append(source_id)
                continue
            state = self.first_journal.get_source_state(source_id)
            if (
                state is None
                or state.spotify_show_id != spotify_show_id(source)
                or not state.coverage_proven
                or state.coverage_cutoff_at > cutoff
            ):
                blocked.append(source_id)
        return tuple(blocked)

    def _playlist_sources_ready(
        self,
        playlist: PlaylistDefinition,
        *,
        now: datetime,
    ) -> bool:
        return not self._playlist_blocking_source_ids(playlist, now=now)

    def _partial_catalogue_evidence(
        self,
        playlist: PlaylistDefinition,
        source_outcomes: dict[SourceId, SourceCycleOutcome],
        *,
        now: datetime,
    ) -> dict[SourceId, frozenset[str]] | None:
        """Only fresh, persisted null-bearing catalogue rows qualify for partial additions."""
        cutoff = now - timedelta(hours=playlist.retention_hours)
        sources = {source.id: source for source in self.config.sources}
        allowed: dict[SourceId, frozenset[str]] = {}
        for source_id in playlist.source_selection.explicit:
            source = sources.get(source_id)
            if source is None or not source.enabled:
                return None
            state = self.first_journal.get_source_state(source_id)
            if state is None or state.spotify_show_id != spotify_show_id(source):
                return None
            if state.coverage_proven and state.coverage_cutoff_at <= cutoff:
                continue
            outcome = source_outcomes.get(source_id)
            if (
                outcome is None
                or not outcome.refreshed
                or not outcome.null_item_count
                or not outcome.partial_episode_ids
                or state.last_refresh_at != now
                or state.coverage_cutoff_at > cutoff
            ):
                return None
            allowed[source_id] = outcome.partial_episode_ids
        return allowed or None

    def _partial_reconcile_playlist(
        self,
        playlist: PlaylistDefinition,
        allowed: dict[SourceId, frozenset[str]],
        episodes: Sequence[SpotifyFirstEpisode],
        sources: dict[SourceId, SourceDefinition],
        client: SpotifyEngineClient,
        session: ProviderAuthorizationSession,
        *,
        now: datetime,
        observe_count: Callable[[int], None] | None = None,
    ) -> PlaylistCycleOutcome | None:
        """Insert verified new items without evictions/replacement when a source is partial."""
        blocked_sources = tuple(allowed)
        try:
            if PendingSnapshotJournal(self.store).get(playlist.id) is not None:
                return None
            partial_build = build_spotify_first_desired_state(
                playlist,
                episodes,
                sources=sources,
                now=now,
                allowed_episode_ids_by_source=allowed,
            )
            if not partial_build.desired.uris:
                return None
            result = reconcile_partial_additions(
                client,
                playlist_id=playlist.id,
                destination_id=playlist.destination.external_id,
                candidate_uris=partial_build.desired.uris,
                max_items=playlist.max_episodes,
                store=self.store,
                mutation_guard=partial(
                    self._provider_mutation_guard,
                    playlist,
                    session.authorization_context,
                ),
                before_write=_abort_partial_write_if_stopping,
                observe_count=observe_count,
            )
        except (
            SpotifyReconciliationError,
            SpotifyApiError,
            SpotifyTransportError,
            SpotifyRateLimitSuppressed,
            PersistenceError,
            ValueError,
        ):
            return self._preserved_playlist_outcome(
                playlist,
                "destination preserved: partial Spotify addition could not be verified",
                now=now,
                blocked_source_ids=blocked_sources,
                block_reason="partial_add_unverified",
            )

        if result.status == "unchanged":
            return None
        if result.status in {"capacity", "pending"}:
            return self._preserved_playlist_outcome(
                playlist,
                "destination preserved: partial add-only mode paused",
                now=now,
                blocked_source_ids=blocked_sources,
                block_reason=(
                    "partial_add_capacity" if result.status == "capacity" else "partial_add_pending"
                ),
            )
        # A verified additive mutation advances the remote snapshot; previous exact
        # desired-state attestations no longer describe the destination.
        with suppress(PersistenceError):
            self.first_journal.clear_destination_verification(playlist.id)
            self.first_journal.clear_degraded_destination_verification(playlist.id)
        base = self._preserved_playlist_outcome(
            playlist,
            "destination partially updated with verified additions; full coverage unproven",
            now=now,
            blocked_source_ids=blocked_sources,
            block_reason="partial_add_only",
        )
        return replace(
            base,
            wrote=True,
            applied_count=result.remote_count,
            write_outcome=MutationOutcome.VERIFIED.value,
            partial_added_count=result.added_count,
        )

    def _destination_skip_evidence(
        self,
        playlist: PlaylistDefinition,
        fingerprint: str,
        *,
        now: datetime,
    ) -> str | None:
        if PendingSnapshotJournal(self.store).get(playlist.id) is not None:
            self.first_journal.clear_degraded_destination_verification(playlist.id)
            return None

        exact = self.first_journal.get_destination_verification(playlist.id)
        if (
            exact is not None
            and exact.destination_id == playlist.destination.external_id
            and exact.desired_fingerprint == fingerprint
            and exact.verified_at <= now
            and now - exact.verified_at < self.destination_audit
        ):
            return _DESTINATION_VERIFICATION_EXACT

        degraded = self.first_journal.get_degraded_destination_verification(playlist.id)
        if degraded is None:
            return None
        if (
            degraded.destination_id != playlist.destination.external_id
            or degraded.desired_fingerprint != fingerprint
            or degraded.verified_at > now
        ):
            self.first_journal.clear_degraded_destination_verification(playlist.id)
            return None
        if now - degraded.verified_at >= self.degraded_destination_audit:
            return None

        attestation = self.store.get_playlist_attestation(playlist.id)
        if (
            attestation is None
            or attestation.destination_id != playlist.destination.external_id
            or attestation.desired_fingerprint != fingerprint
        ):
            self.first_journal.clear_degraded_destination_verification(playlist.id)
            return None
        return _DESTINATION_VERIFICATION_DEGRADED

    def _reconcile_playlist(
        self,
        playlist: PlaylistDefinition,
        build: SpotifyFirstDesiredBuild,
        fingerprint: str,
        client: SpotifyEngineClient,
        session: ProviderAuthorizationSession,
        *,
        now: datetime,
        observe_count: Callable[[int], None] | None = None,
    ) -> PlaylistCycleOutcome:
        desired = build.desired
        stale_escalation = False
        try:
            result = reconcile_spotify_playlist(
                client,
                playlist,
                desired,
                store=self.store,
                mutation_guard=partial(
                    self._provider_mutation_guard,
                    playlist,
                    session.authorization_context,
                ),
                prepare_write=lambda _current: self._rebuild_desired(playlist, now=now),
                snapshot_attested_prewrite=True,
                evidence=ReconciliationEvidence(observe_count=observe_count),
            )
        except SpotifyReconciliationError as exc:
            retry = self._stale_rejection_retry(
                playlist,
                desired,
                client,
                session,
                exc,
                now=now,
                observe_count=observe_count,
            )
            if retry is None:
                return self._record_playlist_failure(
                    playlist,
                    build,
                    fingerprint,
                    exc,
                    now=now,
                )
            result, build = retry
            desired = build.desired
            fingerprint = desired_fingerprint(desired.uris)
            stale_escalation = True
        except (
            SpotifyApiError,
            SpotifyTransportError,
            SpotifyRateLimitSuppressed,
            PersistenceError,
        ) as exc:
            return self._record_playlist_failure(
                playlist,
                build,
                fingerprint,
                exc,
                now=now,
            )

        if result.remote_evidence_qualified:
            self.first_journal.record_destination_verification(
                playlist.id,
                destination_id=playlist.destination.external_id,
                desired_fingerprint=fingerprint,
                verified_at=now,
            )
            self.first_journal.clear_degraded_destination_verification(playlist.id)
        elif (
            result.degraded_evidence_qualified
            and PendingSnapshotJournal(self.store).get(playlist.id) is None
        ):
            self.first_journal.clear_destination_verification(playlist.id)
            self.first_journal.record_degraded_destination_verification(
                playlist.id,
                destination_id=playlist.destination.external_id,
                desired_fingerprint=fingerprint,
                verified_at=now,
            )
        else:
            self.first_journal.clear_destination_verification(playlist.id)
            self.first_journal.clear_degraded_destination_verification(playlist.id)

        self.store.record_playlist_state(
            playlist.id,
            started_at=now,
            finished_at=now,
            ok=True,
            error=result.warning,
        )
        with suppress(PersistenceError):
            clear_partial_add_intent(self.store, playlist.id)
        state = self.store.get_playlist_state(playlist.id)
        return self._playlist_outcome(
            playlist,
            build,
            ok=True,
            applied_count=result.applied_count,
            wrote=result.wrote,
            last_success_at=None if state is None else state.last_success_at,
            fingerprint=fingerprint,
            stale_escalation=stale_escalation,
            error=result.warning,
            write_outcome=result.mutation_outcome.value,
            pending_snapshot_created=(
                None
                if result.pending_snapshot_created is None
                else result.pending_snapshot_created.value
            ),
            pending_snapshot_resolution=(
                None
                if result.pending_snapshot_resolution is None
                else result.pending_snapshot_resolution.value
            ),
            unavailable_media_count=result.unavailable_media_count,
            unavailable_media_phase=(
                None
                if result.unavailable_media_phase is None
                else result.unavailable_media_phase.value
            ),
            destination_verification_kind=(
                _DESTINATION_VERIFICATION_EXACT
                if result.remote_evidence_qualified
                else (
                    _DESTINATION_VERIFICATION_DEGRADED
                    if result.degraded_evidence_qualified
                    else None
                )
            ),
        )

    def _stale_rejection_retry(
        self,
        playlist: PlaylistDefinition,
        old_desired: DesiredPlaylistState,
        client: SpotifyEngineClient,
        session: ProviderAuthorizationSession,
        exc: SpotifyReconciliationError,
        *,
        now: datetime,
        observe_count: Callable[[int], None] | None = None,
    ) -> tuple[PlaylistReconciliationResult, SpotifyFirstDesiredBuild] | None:
        if _caused_by_http_status(exc) != 400:
            return None

        selected = set(playlist.source_selection.explicit)
        sources = {
            source.id: source for source in _required_sources(self.config) if source.id in selected
        }
        cutoff = now - timedelta(hours=playlist.retention_hours)

        try:
            for source in sources.values():
                public = self.detector_journal.get(source.id, spotify_show_id(source))
                snapshot = fetch_source_catalogue(
                    client,
                    source,
                    now=now,
                    cutoff=cutoff,
                    max_pages=self.max_catalogue_pages,
                    public_release_evidence=PublicReleaseEvidence.from_state(public),
                )
                if not snapshot.coverage_proven and not snapshot.null_item_count:
                    return None
                self._apply_source_catalogue_refresh(
                    source,
                    snapshot,
                    now=now,
                    reason=RefreshReason.STALE_ESCALATION,
                    detector_episode_id=None if public is None else public.last_episode_id,
                    cutoff=cutoff,
                    public=public,
                )
                if not snapshot.coverage_proven:
                    return None

            build = self._rebuild_build(playlist, now=now)
            removed = set(old_desired.uris) - set(build.desired.uris)
            if not removed:
                return None

            result = reconcile_spotify_playlist(
                client,
                playlist,
                build.desired,
                store=self.store,
                mutation_guard=partial(
                    self._provider_mutation_guard,
                    playlist,
                    session.authorization_context,
                ),
                prepare_write=lambda _current: self._rebuild_desired(playlist, now=now),
                snapshot_attested_prewrite=False,
                evidence=ReconciliationEvidence(observe_count=observe_count),
            )
            return result, build
        except (
            CatalogueResponseError,
            SpotifyApiError,
            SpotifyTransportError,
            SpotifyRateLimitSuppressed,
            PersistenceError,
            SpotifyReconciliationError,
            ValueError,
        ):
            return None

    def _rebuild_build(
        self,
        playlist: PlaylistDefinition,
        *,
        now: datetime,
    ) -> SpotifyFirstDesiredBuild:
        return build_spotify_first_desired_state(
            playlist,
            self.first_journal.list_episodes(),
            sources={source.id: source for source in self.config.sources},
            now=now,
        )

    def _rebuild_desired(
        self,
        playlist: PlaylistDefinition,
        *,
        now: datetime,
    ) -> DesiredPlaylistState:
        return self._rebuild_build(playlist, now=now).desired

    @contextmanager
    def _provider_mutation_guard(
        self,
        playlist: PlaylistDefinition,
        authorization_context: str,
    ) -> Iterator[None]:
        if not self._authorization_context_matches(authorization_context):
            raise SpotifyReconciliationError(
                "Spotify authorization changed during cycle; destination preserved"
            )
        if self.playlist_mutation_guard is None:
            yield
            return
        with self.playlist_mutation_guard(playlist):
            if not self._authorization_context_matches(authorization_context):
                raise SpotifyReconciliationError(
                    "Spotify authorization changed during cycle; destination preserved"
                )
            yield

    def _authorization_context_matches(self, expected: str) -> bool:
        try:
            current = self.raw_auth.authorization_context()
        except Exception:
            return False
        return isinstance(current, str) and current == expected

    def _record_playlist_failure(
        self,
        playlist: PlaylistDefinition,
        build: SpotifyFirstDesiredBuild,
        fingerprint: str,
        exc: Exception,
        *,
        now: datetime,
    ) -> PlaylistCycleOutcome:
        self.first_journal.clear_destination_verification(playlist.id)
        self.store.record_playlist_state(
            playlist.id,
            started_at=now,
            finished_at=now,
            ok=False,
            error=_safe_error(exc),
        )
        state = self.store.get_playlist_state(playlist.id)
        return self._playlist_outcome(
            playlist,
            build,
            ok=False,
            applied_count=None,
            wrote=None,
            last_success_at=None if state is None else state.last_success_at,
            fingerprint=fingerprint,
            error=_safe_error(exc),
            write_outcome=MutationOutcome.NOT_ATTEMPTED.value,
        )

    def _preserved_playlist_outcome(
        self,
        playlist: PlaylistDefinition,
        error: str,
        *,
        build: SpotifyFirstDesiredBuild | None = None,
        fingerprint: str | None = None,
        now: datetime,
        blocked_source_ids: tuple[SourceId, ...] = (),
        block_reason: str | None = None,
    ) -> PlaylistCycleOutcome:
        self.store.record_playlist_state(
            playlist.id,
            started_at=now,
            finished_at=now,
            ok=False,
            error=error,
        )
        state = self.store.get_playlist_state(playlist.id)
        if build is None:
            return PlaylistCycleOutcome(
                playlist_id=playlist.id,
                ok=False,
                desired_count=0,
                applied_count=None,
                wrote=None,
                last_success_at=None if state is None else state.last_success_at,
                error=error,
                desired_fingerprint=fingerprint,
                write_outcome=MutationOutcome.NOT_ATTEMPTED.value,
                blocked_source_ids=blocked_source_ids,
                block_reason=block_reason,
            )
        return self._playlist_outcome(
            playlist,
            build,
            ok=False,
            applied_count=None,
            wrote=None,
            last_success_at=None if state is None else state.last_success_at,
            fingerprint=fingerprint or desired_fingerprint(build.desired.uris),
            error=error,
            write_outcome=MutationOutcome.NOT_ATTEMPTED.value,
        )

    def _playlist_outcome(
        self,
        playlist: PlaylistDefinition,
        build: SpotifyFirstDesiredBuild,
        *,
        ok: bool,
        applied_count: int | None,
        wrote: bool | None,
        last_success_at: datetime | None,
        fingerprint: str,
        local_skip: bool = False,
        stale_escalation: bool = False,
        error: str | None = None,
        write_outcome: str | None = None,
        pending_snapshot_created: str | None = None,
        pending_snapshot_resolution: str | None = None,
        unavailable_media_count: int = 0,
        unavailable_media_phase: str | None = None,
        destination_verification_kind: str | None = None,
    ) -> PlaylistCycleOutcome:
        uris = build.desired.uris
        encoded = json.dumps({"uris": list(uris)}, separators=(",", ":")).encode("utf-8")
        valid = sum(is_spotify_episode_uri(uri) for uri in uris)
        return PlaylistCycleOutcome(
            playlist_id=playlist.id,
            ok=ok,
            desired_count=len(uris),
            applied_count=applied_count,
            wrote=wrote,
            last_success_at=last_success_at,
            error=error,
            duration_decisions=build.desired.duration_decisions,
            duration_unavailable_count=build.duration_unavailable_count,
            request_item_count=len(uris),
            request_payload_bytes=len(encoded),
            valid_uri_count=valid,
            invalid_uri_count=len(uris) - valid,
            duplicate_count=len(uris) - len(set(uris)),
            desired_fingerprint=fingerprint,
            local_skip=local_skip,
            stale_escalation=stale_escalation,
            write_outcome=write_outcome,
            pending_snapshot_created=pending_snapshot_created,
            pending_snapshot_resolution=pending_snapshot_resolution,
            unavailable_media_count=unavailable_media_count,
            unavailable_media_phase=unavailable_media_phase,
            destination_verification_kind=destination_verification_kind,
        )


class EngineScheduler:
    """Run one engine sequentially at a bounded cadence inside the durable process."""

    def __init__(
        self,
        runner: EngineCycleRunner,
        status: OperationalStatus,
        *,
        interval: timedelta = DEFAULT_ENGINE_INTERVAL,
        clock: Clock | None = None,
        process_stop_event: threading.Event | None = None,
    ) -> None:
        if interval <= timedelta(0):
            raise ValueError("engine interval must be positive")
        self.runner = runner
        self.status = status
        self.interval = interval
        self.clock = clock or _utc_now
        self.process_stop_event = process_stop_event
        self._wake_event = threading.Event()
        self._cadence_lock = threading.Lock()
        self._deadline: float | None = None

    def set_interval(self, interval: timedelta) -> None:
        """Re-arm a waiting cycle without requesting an immediate provider cycle."""
        if interval <= timedelta(0):
            raise ValueError("engine interval must be positive")
        with self._cadence_lock:
            if interval == self.interval:
                return
            self.interval = interval
            if self._deadline is not None:
                self._deadline = time.monotonic() + interval.total_seconds()
                self.status.set_next_run(as_utc(self.clock()) + interval)

    def _stop_requested(self, scheduler_stop: threading.Event) -> bool:
        process_stop = self.process_stop_event
        return scheduler_stop.is_set() or (process_stop is not None and process_stop.is_set())

    def wake(self) -> None:
        self._wake_event.set()

    def run(self, stop_event: threading.Event) -> None:
        while not self._stop_requested(stop_event):
            self.status.begin_cycle()
            cycle_stop_events = (
                (stop_event,)
                if self.process_stop_event is None
                else (stop_event, self.process_stop_event)
            )
            token = _SCHEDULER_CYCLE_STOP.set(cycle_stop_events)
            try:
                result = self.runner.run_cycle()
            except Exception as exc:  # noqa: BLE001
                observed_at = as_utc(self.clock())
                result = EngineCycleResult(
                    started_at=observed_at,
                    finished_at=observed_at,
                    ok=False,
                    sources=(),
                    playlists=(),
                    error=f"unexpected engine failure: {type(exc).__name__}",
                )
            finally:
                _SCHEDULER_CYCLE_STOP.reset(token)

            if self._stop_requested(stop_event):
                self.status.finish_cycle(result, next_run_at=None)
                break

            with self._cadence_lock:
                self._deadline = time.monotonic() + self.interval.total_seconds()
                self.status.finish_cycle(
                    result,
                    next_run_at=as_utc(self.clock()) + self.interval,
                )
            self._wait_for_wake_or_stop(stop_event)

        with self._cadence_lock:
            self._deadline = None
            self.status.set_next_run(None)

    def _wait_for_wake_or_stop(self, stop_event: threading.Event) -> None:
        while not self._stop_requested(stop_event):
            with self._cadence_lock:
                assert self._deadline is not None
                remaining = self._deadline - time.monotonic()
                if remaining <= 0:
                    self._deadline = None
                    return
            if self._wake_event.wait(min(remaining, 0.25)):
                with self._cadence_lock:
                    self._wake_event.clear()
                    self._deadline = None
                return


def _required_sources(config: EngineConfig) -> tuple[SourceDefinition, ...]:
    required_ids = {
        source_id
        for playlist in config.playlists
        if playlist.enabled
        for source_id in playlist.source_selection.explicit
    }
    return tuple(
        source for source in config.sources if source.enabled and source.id in required_ids
    )


def _max_retention(config: EngineConfig, source_id: SourceId) -> int:
    return max(
        (
            playlist.retention_hours
            for playlist in config.playlists
            if playlist.enabled and source_id in playlist.source_selection.explicit
        ),
        default=48,
    )


def _detector_ok(public: PublicDetectorState | None, observed_at: datetime) -> bool:
    if public is None:
        return False
    return bool(
        public.last_detector_success_at is not None
        and (
            public.last_failure_at is None
            or public.last_detector_success_at >= public.last_failure_at
        )
        and public.last_detector_success_at <= observed_at
    )


def _possible_false_negative(
    reason: RefreshReason,
    detector_episode_id: str | None,
    api_latest_id: str | None,
) -> bool:
    return bool(
        reason is RefreshReason.INACTIVITY_AUDIT
        and detector_episode_id is not None
        and api_latest_id is not None
        and detector_episode_id != api_latest_id
    )


def _caused_by_http_status(exc: BaseException) -> int | None:
    current: BaseException | None = exc
    while current is not None:
        if isinstance(current, SpotifyApiError):
            return current.status
        current = current.__cause__
    return None


def _safe_error(exc: Exception) -> str:
    if isinstance(exc, SpotifyRateLimitBackoffActive):
        return "Spotify rate-limit cooldown is active; destination preserved"
    if isinstance(exc, SpotifyRateLimitStateUnavailable):
        return "Spotify rate-limit state is unavailable; destination preserved"
    if isinstance(exc, SpotifyRateLimitSuppressed):
        return "Spotify request suppressed by global rate-limit cooldown"
    if isinstance(exc, SpotifyApiError):
        return f"Spotify API request failed (http_status={exc.status})"
    if isinstance(exc, SpotifyTransportError):
        return "Spotify request failed due to a transport error"
    if isinstance(exc, CatalogueResponseError):
        return "Spotify catalogue response was invalid"
    if isinstance(exc, PersistenceError):
        return "Spotify-first persistence is unavailable"
    if isinstance(exc, SpotifyReconciliationError):
        return str(exc)
    if isinstance(exc, SpotifyAuthError):
        return "Spotify authorization is unavailable"
    return type(exc).__name__


def _spotify_client(
    access_token: str,
    *,
    metrics: SpotifyRequestMetrics,
) -> SpotifyEngineClient:
    return SpotifyClient(access_token=access_token, metrics=metrics)


def _utc_now() -> datetime:
    return datetime.now(UTC)
