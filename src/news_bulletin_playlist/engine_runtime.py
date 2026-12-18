from __future__ import annotations

import html
import json
import os
import signal
import threading
import urllib.parse
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import partial
from http import HTTPStatus
from http.server import HTTPServer
from pathlib import Path
from time import monotonic
from types import FrameType

from news_bulletin_playlist import __version__
from news_bulletin_playlist.catalog import BUILTIN_CATALOG
from news_bulletin_playlist.custom_cover_assets import (
    CustomCoverAssetError,
    CustomCoverAssetStore,
    is_uploaded_cover_id,
)
from news_bulletin_playlist.custom_playlist_templates import CUSTOM_DEFAULT_COVER_ID
from news_bulletin_playlist.diagnostics import (
    DiagnosticEventStore,
    DiagnosticSeverity,
    DiagnosticValue,
)
from news_bulletin_playlist.effective_config import (
    _reject_obsolete_configuration,
    load_effective_config,
)
from news_bulletin_playlist.engine import (
    DEFAULT_ENGINE_INTERVAL,
    Clock,
    EngineCycleResult,
    EngineCycleRunner,
    EngineRunner,
    EngineScheduler,
    OperationalStatus,
    OperationalStatusSnapshot,
    SpotifyAuthProvider,
    SpotifyClientFactory,
    scheduler_stop_requested,
)
from news_bulletin_playlist.engine_cycle_synchronization import EngineCycleSynchronization
from news_bulletin_playlist.engine_observability import InstrumentedEngineCycleRunner
from news_bulletin_playlist.inspection_fence import inspection_requested, startup_gate
from news_bulletin_playlist.lan_admin import LanAdminHandler, build_engine_runtime_auth
from news_bulletin_playlist.managed_admin import (
    ManagedAdminError,
    ManagedAdminService,
    PlaylistProvisioningClient,
    SpotifyMetadataSyncOutcome,
    SpotifyPlaylistSyncError,
)
from news_bulletin_playlist.managed_admin_web import (
    duration_minutes_from_form,
    playlist_id_from_form,
    render_managed_admin_page,
    single_form_value,
)
from news_bulletin_playlist.managed_state import (
    ManagedStateError,
    effective_sources,
)
from news_bulletin_playlist.migrated_covers import MigratedCoverAssets, MigratedCoverError
from news_bulletin_playlist.models import (
    EngineConfig,
    OrderingPolicy,
    PlaylistDefinition,
    PlaylistId,
)
from news_bulletin_playlist.owner_cover_upload import (
    MAX_MULTIPART_BYTES,
    CoverUploadRequestError,
    parse_owner_cover_multipart,
)
from news_bulletin_playlist.persistence import PersistenceError, SQLiteStore
from news_bulletin_playlist.reconciliation import SpotifyReconciliationError
from news_bulletin_playlist.runtime import (
    DEFAULT_DATA_DIR,
    DEFAULT_HEALTH_HOST,
    DEFAULT_HEALTH_PORT,
    _data_dir_ready,
    initialize_runtime_storage,
)
from news_bulletin_playlist.runtime_diagnostics import OperationalDiagnostics
from news_bulletin_playlist.scheduler_interval import (
    SchedulerIntervalConfiguration,
    SchedulerIntervalError,
    SchedulerIntervalSetting,
    SchedulerIntervalStore,
    parse_interval_seconds,
)
from news_bulletin_playlist.scheduler_interval_web import render_scheduler_settings_page
from news_bulletin_playlist.source_admin import SourceAdminService
from news_bulletin_playlist.source_audit_jobs import SourceAuditJobs
from news_bulletin_playlist.spotify.auth import (
    AuthorizationState,
    SpotifyAuthError,
    SpotifyAuthService,
)
from news_bulletin_playlist.spotify.authorization_display import authorization_state_label
from news_bulletin_playlist.spotify.client import (
    SpotifyApiError,
    SpotifyClient,
    SpotifyTransportError,
)
from news_bulletin_playlist.spotify.first_persistence import SpotifyFirstJournal
from news_bulletin_playlist.spotify.public_detector import (
    PublicDetector,
    PublicDetectorJournal,
    PublicShowClient,
)
from news_bulletin_playlist.spotify_backoff import (
    ProviderAuthorizationSession,
    SpotifyRateLimitBackoffActive,
    SpotifyRateLimitGuardAuth,
    SpotifyRateLimitGuardClient,
    SpotifyRateLimitJournal,
    SpotifyRateLimitStateUnavailable,
)
from news_bulletin_playlist.spotify_metrics import SpotifyRequestMetrics
from news_bulletin_playlist.v11_managed_adapter import (
    ForwardOnlyManagedStateStore,
    open_managed_state_store,
)
from news_bulletin_playlist.web_locale import current_language, tr
from news_bulletin_playlist.web_ui import playlist_overflow_warning

_INTERVAL_SECONDS_ENV = "NEWS_PLAYLIST_INTERVAL_SECONDS"
_SPOTIFY_INACTIVITY_HOURS_ENV = "NEWS_PLAYLIST_SPOTIFY_INACTIVITY_HOURS"
_MIN_RUNTIME_INTERVAL = timedelta(minutes=1)
_SCHEDULER_SHUTDOWN_WAIT_SECONDS = 10.0
_BUNDLED_COVER_DIR = Path("/opt/news-bulletin-playlist/covers")
_ADMIN_NOTICE_MESSAGES = {
    "scheduler-interval-saved": "Scheduler interval saved locally.",
    "scheduler-interval-uncertain": (
        "Scheduler interval applied, but disk durability could not be confirmed. "
        "Inspect the saved setting before restarting."
    ),
    "playlist-activated": "Playlist activated successfully.",
    "playlist-activated-cover-pending": (
        "Spotify playlist created with initial project attribution, but its cover "
        "could not be applied. Use Apply Spotify metadata & cover to retry."
    ),
    "playlist-settings-saved": "Playlist settings saved successfully.",
    "playlist-ordering-saved": "Playback order saved locally.",
    "spotify-sync-applied": "Spotify metadata and cover applied successfully.",
    "playlist-stopped": "Playlist is no longer managed.",
    "playlist-provisioning-adopted": "Existing Spotify playlist adopted successfully.",
    "playlist-existing-relinked": (
        "Existing Spotify playlist linked to the imported draft in PAUSED mode. "
        "No Spotify data was changed. Resume it explicitly after reviewing the settings."
    ),
    "playlist-provisioning-cleared": "Uncertain playlist creation state cleared successfully.",
    "local-draft-created": "Custom playlist draft saved locally.",
    "local-example-created": "Playlist example saved as a local draft; Spotify was not contacted.",
    "local-draft-updated": "Custom playlist draft updated locally.",
    "local-draft-deleted": "Custom playlist draft deleted locally.",
    "owner-template-updated": "Owner template updated locally; Spotify was not contacted.",
    "owner-template-deleted": "Owner template deleted locally; Spotify was not contacted.",
    "owner-cover-uploaded": (
        "Custom cover saved locally. For an existing Spotify playlist, "
        "use Apply Spotify metadata & cover to publish this change."
    ),
    "local-quarantine-discarded": "Damaged draft discarded locally after backup confirmation.",
}
_ADMIN_POST_NOTICE_KEYS = {
    "/admin/playlists/activate": "playlist-activated",
    "/admin/playlists/relink": "playlist-existing-relinked",
    "/admin/playlists/update": "playlist-settings-saved",
    "/admin/playlists/ordering": "playlist-ordering-saved",
    "/admin/playlists/templates/ordering": "playlist-ordering-saved",
    "/admin/playlists/sync": "spotify-sync-applied",
    "/admin/playlists/stop": "playlist-stopped",
    "/admin/provisioning/adopt": "playlist-provisioning-adopted",
    "/admin/provisioning/clear": "playlist-provisioning-cleared",
    "/admin/playlists/templates/create": "local-draft-created",
    "/admin/playlists/templates/from-example": "local-example-created",
    "/admin/playlists/templates/update": "local-draft-updated",
    "/admin/playlists/templates/owner/update": "owner-template-updated",
    "/admin/playlists/templates/owner/delete": "owner-template-deleted",
    "/admin/playlists/templates/delete": "local-draft-deleted",
    "/admin/playlists/templates/quarantine/discard": "local-quarantine-discarded",
}
_MANAGED_POST_PATHS = frozenset(_ADMIN_POST_NOTICE_KEYS)


class AuthSynchronization:
    """Serialize token refresh and Web UI authorization against one credential store."""

    def __init__(self) -> None:
        self._lock = threading.RLock()

    @contextmanager
    def hold(self) -> Iterator[None]:
        with self._lock:
            yield


class ConfigurationSynchronization:
    """Serialize durable configuration snapshots/mutations and guarded playlist writes."""

    def __init__(self) -> None:
        self._lock = threading.RLock()

    @contextmanager
    def hold(self) -> Iterator[None]:
        with self._lock:
            yield


class _LockedAuthProvider:
    def __init__(self, service: SpotifyAuthService, synchronization: AuthSynchronization) -> None:
        self.service = service
        self.synchronization = synchronization

    def get_access_token(self, *, now: datetime | None = None) -> str:
        with self.synchronization.hold():
            return self.service.get_access_token(now=now)

    def authorization_context(self) -> str | None:
        """Read non-secret grant provenance under the production auth lock."""
        with self.synchronization.hold():
            return self.service.authorization_context()

    def acquire_provider_session(
        self, *, now: datetime | None = None
    ) -> ProviderAuthorizationSession:
        """Bind a token to its non-secret authorization generation under one auth lock."""
        with self.synchronization.hold():
            token = self.service.get_access_token(now=now)
            context = self.service.authorization_context()
            if context is None:
                raise SpotifyAuthError("Spotify authorization context is unavailable")
            return ProviderAuthorizationSession(token, context)


class _MutableOperationalStatus(OperationalStatus):
    """Keep historical cycle data while the managed scheduler switches on or off."""

    def set_configured(self, configured: bool) -> None:
        with self._lock:
            self._configured = configured
            if not configured:
                # The worker can still be draining a cycle after stopping scheduling.
                # Only its completion handler should clear the running indicator.
                self._next_run_at = None


class EngineLifecycleController:
    """Start, wake and drain one scheduler as active managed playlists change."""

    def __init__(
        self,
        runner: EngineCycleRunner,
        *,
        interval: timedelta,
        diagnostics: OperationalDiagnostics | None = None,
        process_stop_event: threading.Event | None = None,
    ) -> None:
        self.runner = runner
        self.interval = interval
        self.diagnostics = diagnostics
        self.process_stop_event = process_stop_event
        self.status = _MutableOperationalStatus(configured=False)
        self._scheduler: EngineScheduler | None = None
        self._scheduler_stop: threading.Event | None = None
        self._scheduler_thread: threading.Thread | None = None
        self._draining_threads: list[threading.Thread] = []
        self._restart_waiter: threading.Thread | None = None
        self._inspection_held = False
        self._lock = threading.RLock()

    def _process_stopping(self) -> bool:
        event = self.process_stop_event
        return event is not None and event.is_set()

    @property
    def scheduler(self) -> EngineScheduler | None:
        with self._lock:
            return self._scheduler

    def hold_for_inspection(self) -> None:
        """Prevent all scheduler starts/wakes until a separate process restart.

        This process-scoped latch cannot be released through an Admin action or
        by removing the durable marker while the runtime remains active.
        """
        with self._lock:
            if self._scheduler is not None or self._draining_threads:
                raise RuntimeError("Cannot inspect after starting a scheduler")
            self._inspection_held = True
            self.status.set_configured(False)

    def reconcile(self, *, configured: bool) -> None:
        """Make scheduler existence match whether any effective playlist is active."""
        with self._lock:
            if self._process_stopping() or self._inspection_held:
                configured = False
            self.status.set_configured(configured)
            self._prune_draining_locked()
            if configured:
                if self._scheduler is not None:
                    self._wake_scheduler_locked()
                elif self._draining_threads:
                    self._ensure_restart_waiter_locked()
                else:
                    self._start_scheduler_locked()
                return
            self._request_scheduler_stop_locked()

    def set_interval(self, interval: timedelta) -> None:
        """Update the existing scheduler or its future start, without reconciling."""
        if interval < _MIN_RUNTIME_INTERVAL:
            raise ValueError("Scheduler interval must be at least 60 seconds")
        with self._lock:
            if self._inspection_held or self._process_stopping():
                return
            self.interval = interval
            if self._scheduler is not None:
                self._scheduler.set_interval(interval)

    def wake(self) -> None:
        with self._lock:
            if self._inspection_held:
                return
            if self._scheduler is not None:
                self._wake_scheduler_locked()

    def shutdown(self) -> bool:
        """Return whether all scheduler workers drained before the bounded wait.

        A false result does not cancel an in-flight write and must not be
        reported as a completed runtime shutdown.
        """
        with self._lock:
            self.status.set_configured(False)
            self._request_scheduler_stop_locked()
            draining = tuple(self._draining_threads)
        # One total stop budget, not one full timeout for each draining worker.
        # Never cancel an in-flight provider mutation: report remaining workers
        # as incomplete and let the read-before-write recovery contract apply.
        deadline = monotonic() + _SCHEDULER_SHUTDOWN_WAIT_SECONDS
        for scheduler_thread in draining:
            scheduler_thread.join(timeout=max(0.0, deadline - monotonic()))
        still_running = [thread for thread in draining if thread.is_alive()]
        with self._lock:
            self._prune_draining_locked()
        if still_running:
            self._emit_scheduler(
                DiagnosticSeverity.WARNING,
                "scheduler_shutdown_timeout",
                details={
                    "phase": "scheduler",
                    "cycle_in_progress": self.status.snapshot().running,
                },
            )
        return not still_running

    def _start_scheduler_locked(self) -> None:
        scheduler = EngineScheduler(
            self.runner,
            self.status,
            interval=self.interval,
            process_stop_event=self.process_stop_event,
        )
        scheduler_stop = threading.Event()
        scheduler_thread = threading.Thread(
            target=scheduler.run,
            args=(scheduler_stop,),
            name="news-playlist-engine",
            daemon=True,
        )
        self._scheduler = scheduler
        self._scheduler_stop = scheduler_stop
        self._scheduler_thread = scheduler_thread
        scheduler_thread.start()
        self._emit_scheduler(
            DiagnosticSeverity.INFO,
            "scheduler_started",
            details={"next_state": "running"},
        )

    def _wake_scheduler_locked(self) -> None:
        scheduler = self._scheduler
        if scheduler is None:
            return
        scheduler.wake()
        self._emit_scheduler(
            DiagnosticSeverity.INFO,
            "scheduler_wake_requested",
            details={"next_state": "running"},
        )

    def _request_scheduler_stop_locked(self) -> None:
        scheduler = self._scheduler
        scheduler_stop = self._scheduler_stop
        scheduler_thread = self._scheduler_thread
        self._scheduler = None
        self._scheduler_stop = None
        self._scheduler_thread = None
        if scheduler is None or scheduler_stop is None or scheduler_thread is None:
            return
        scheduler_stop.set()
        scheduler.wake()
        self._emit_scheduler(
            DiagnosticSeverity.INFO,
            "scheduler_stop_requested",
            details={"next_state": "stopped"},
        )
        if scheduler_thread.is_alive() and scheduler_thread not in self._draining_threads:
            self._draining_threads.append(scheduler_thread)

    def _emit_scheduler(
        self,
        severity: DiagnosticSeverity,
        event_name: str,
        *,
        details: dict[str, DiagnosticValue] | None = None,
    ) -> None:
        diagnostics = self.diagnostics
        if diagnostics is None:
            return
        diagnostics.emit(
            occurred_at=datetime.now(UTC),
            severity=severity,
            component="scheduler",
            event_name=event_name,
            details=details,
        )

    def _prune_draining_locked(self) -> None:
        self._draining_threads = [thread for thread in self._draining_threads if thread.is_alive()]

    def _ensure_restart_waiter_locked(self) -> None:
        if self._restart_waiter is not None and self._restart_waiter.is_alive():
            return
        restart_waiter = threading.Thread(
            target=self._restart_after_drain,
            name="news-playlist-engine-restart",
            daemon=True,
        )
        self._restart_waiter = restart_waiter
        restart_waiter.start()

    def _restart_after_drain(self) -> None:
        while True:
            with self._lock:
                self._prune_draining_locked()
                if not self._draining_threads:
                    self._restart_waiter = None
                    if self._process_stopping():
                        # An in-flight stop may race with an already queued restart.
                        self.status.set_configured(False)
                    elif self.status.snapshot().configured and self._scheduler is None:
                        self._start_scheduler_locked()
                    return
                draining = tuple(self._draining_threads)
            for scheduler_thread in draining:
                scheduler_thread.join(timeout=0.25)


class ReloadingEngineCycleRunner:
    """Reload managed configuration per cycle and run the authoritative Spotify-first engine."""

    def __init__(
        self,
        data_dir: Path,
        environ: Mapping[str, str],
        store: SQLiteStore,
        auth: SpotifyAuthProvider,
        public_detector: PublicDetector,
        detector_journal: PublicDetectorJournal,
        first_journal: SpotifyFirstJournal,
        configuration_synchronization: ConfigurationSynchronization | None = None,
        *,
        client_factory: SpotifyClientFactory | None = None,
        clock: Clock | None = None,
        request_metrics: SpotifyRequestMetrics | None = None,
        source_inactivity: timedelta = timedelta(hours=24),
        cycle_synchronization: EngineCycleSynchronization | None = None,
    ) -> None:
        self.data_dir = data_dir
        self.environ = environ
        self.store = store
        self.auth = auth
        self.public_detector = public_detector
        self.detector_journal = detector_journal
        self.first_journal = first_journal
        self.configuration_synchronization = configuration_synchronization
        self.client_factory = client_factory
        self.clock = clock
        self.request_metrics = request_metrics
        self.source_inactivity = source_inactivity
        self.cycle_synchronization = cycle_synchronization
        self._previous_config: EngineConfig | None = None

    def run_cycle(self) -> EngineCycleResult:
        gate = self.cycle_synchronization
        if gate is None:
            return self._run_cycle()
        with gate.hold_cycle():
            return self._run_cycle()

    def _run_cycle(self) -> EngineCycleResult:
        started_at = datetime.now(UTC)
        synchronization = self.configuration_synchronization
        try:
            if synchronization is None:
                config = _load_runtime_config(self.data_dir, self.environ)
            else:
                with synchronization.hold():
                    config = _load_runtime_config(self.data_dir, self.environ)
        except RuntimeError as exc:
            return EngineCycleResult(
                started_at=started_at,
                finished_at=datetime.now(UTC),
                ok=False,
                sources=(),
                playlists=(),
                error=str(exc),
            )
        if config is None:
            return EngineCycleResult(
                started_at=started_at,
                finished_at=datetime.now(UTC),
                ok=False,
                sources=(),
                playlists=(),
                error="production engine configuration is no longer available",
            )

        playlist_mutation_guard = partial(self._playlist_mutation_guard, config)
        result = EngineRunner(
            config,
            self.store,
            self.auth,
            self.public_detector,
            self.detector_journal,
            self.first_journal,
            client_factory=self.client_factory,
            clock=self.clock,
            playlist_mutation_guard=playlist_mutation_guard,
            request_metrics=self.request_metrics,
            source_inactivity=self.source_inactivity,
        ).run_cycle()
        changed = config != self._previous_config
        self._previous_config = config
        return replace(result, configuration_changed=changed)

    @contextmanager
    def _playlist_mutation_guard(
        self,
        expected_config: EngineConfig,
        expected_playlist: PlaylistDefinition,
    ) -> Iterator[None]:
        synchronization = self.configuration_synchronization
        if synchronization is None:
            if scheduler_stop_requested():
                raise SpotifyReconciliationError(
                    "scheduler stopping before write; Spotify destination preserved"
                )
            yield
            return

        expected_contract = _playlist_write_contract(expected_config, expected_playlist.id)
        with synchronization.hold():
            # Check *after* the lock wait too, so an Admin config operation
            # cannot hide a stop request that arrived while we were blocked.
            if scheduler_stop_requested():
                raise SpotifyReconciliationError(
                    "scheduler stopping before write; Spotify destination preserved"
                )
            try:
                current_config = _load_runtime_config(self.data_dir, self.environ)
            except RuntimeError as exc:
                raise SpotifyReconciliationError(
                    "playlist configuration became unavailable during cycle; "
                    "Spotify destination preserved"
                ) from exc
            current_contract = (
                None
                if current_config is None
                else _playlist_write_contract(current_config, expected_playlist.id)
            )
            if current_contract != expected_contract:
                raise SpotifyReconciliationError(
                    f"playlist {expected_playlist.id} configuration changed during cycle; "
                    "Spotify destination preserved"
                )
            # A stop may also arrive during the configuration reload itself.
            if scheduler_stop_requested():
                raise SpotifyReconciliationError(
                    "scheduler stopping before write; Spotify destination preserved"
                )
            yield


def _playlist_write_contract(
    config: EngineConfig,
    playlist_id: PlaylistId,
) -> tuple[object, ...] | None:
    playlist = next(
        (candidate for candidate in config.playlists if candidate.id == playlist_id),
        None,
    )
    if playlist is None or not playlist.enabled:
        return None
    selected_source_ids = tuple(playlist.source_selection.explicit)
    by_id = {source.id: source for source in config.sources}
    selected_sources = []
    for source_id in selected_source_ids:
        source = by_id.get(source_id)
        if source is None:
            # This cannot describe a valid runtime configuration, but it must block a stale
            # write rather than accidentally omitting a selected source from the contract.
            return None
        selected_sources.append(
            (
                str(source.id),
                source.enabled,
                str(source.timezone),
                str(source.parser_id),
                source.temporal_strategy.value,
                source.public_release_mode.value,
                source.collection_filter_id,
                tuple(
                    sorted(
                        (reference.system, reference.resource_type, reference.external_id)
                        for reference in source.external_references
                    )
                ),
            )
        )
    return (
        str(playlist.id),
        playlist.enabled,
        str(playlist.destination.adapter_id),
        playlist.destination.external_id,
        tuple(str(source_id) for source_id in selected_source_ids),
        playlist.retention_hours,
        playlist.max_episodes,
        playlist.ordering.value,
        playlist.duration_policy.default_max_seconds,
        playlist.duration_policy.default_min_seconds,
        tuple(
            (
                exception.id,
                str(exception.source_id),
                exception.edition_local_time.isoformat(),
                exception.max_seconds,
            )
            for exception in playlist.duration_policy.exceptions
        ),
        tuple(selected_sources),
    )


class OperationalHealthHandler(LanAdminHandler):
    """Serve read-only status plus authenticated managed-playlist administration."""

    _content_security_policy = (
        "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; base-uri 'none'; "
        "form-action 'self'; frame-ancestors 'none'"
    )
    operational_status: OperationalStatus | None = None
    engine_lifecycle: EngineLifecycleController | None = None
    scheduler_interval_config: SchedulerIntervalConfiguration | None = None
    auth_synchronization: AuthSynchronization | None = None
    configuration_synchronization: ConfigurationSynchronization | None = None
    managed_admin_service: ManagedAdminService | None = None
    managed_admin_auth: SpotifyAuthProvider | None = None
    source_admin_service: SourceAdminService | None = None
    source_audit_jobs: SourceAuditJobs | None = None
    diagnostic_store: DiagnosticEventStore | None = None
    playlist_overflow_store: SQLiteStore | None = None
    spotify_request_metrics: SpotifyRequestMetrics | None = None
    operational_diagnostics: OperationalDiagnostics | None = None

    def _scheduler_interval_setting(self) -> SchedulerIntervalSetting | None:
        config = self.scheduler_interval_config
        return None if config is None else config.setting

    def _inspection_locked(self) -> None:
        self._reply(
            HTTPStatus.LOCKED,
            tr(
                "Spotify reconciliation inspection is active. "
                "All administration writes are blocked until the separately confirmed "
                "inspection release and a normal restart."
            ).encode("utf-8"),
            content_type="text/plain; charset=utf-8",
        )

    def _spotify_state(self) -> AuthorizationState | None:
        synchronization = self.auth_synchronization
        if synchronization is None:
            return super()._spotify_state()
        with synchronization.hold():
            return super()._spotify_state()

    def _handle_spotify_callback(self, query: str) -> None:
        if self.inspection_hold:
            self._inspection_locked()
            return
        synchronization = self.auth_synchronization
        if synchronization is None:
            super()._handle_spotify_callback(query)
            return
        with synchronization.hold():
            super()._handle_spotify_callback(query)

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        if self.inspection_hold and self.path not in {"/admin/login", "/admin/logout"}:
            self._inspection_locked()
            return
        try:
            parsed = urllib.parse.urlsplit(self.path)
        except ValueError:
            self._reply(HTTPStatus.BAD_REQUEST, tr("Invalid request").encode("utf-8"))
            return
        if parsed.path == "/admin/scheduler/interval":
            self._handle_scheduler_interval()
            return
        if parsed.path == "/admin/owner-covers/upload":
            self._handle_owner_cover_upload()
            return
        if parsed.path in _MANAGED_POST_PATHS and self.managed_admin_service is not None:
            self._handle_managed_post(parsed.path)
            return

        before = self._spotify_state()
        synchronization = self.auth_synchronization
        if synchronization is None:
            super().do_POST()
        else:
            with synchronization.hold():
                super().do_POST()
        after = self._spotify_state()
        if before is not AuthorizationState.CONNECTED and after is AuthorizationState.CONNECTED:
            lifecycle = self.engine_lifecycle
            if lifecycle is not None:
                lifecycle.wake()

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        try:
            parsed = urllib.parse.urlsplit(self.path)
        except ValueError:
            self._reply(HTTPStatus.BAD_REQUEST, tr("Invalid request").encode("utf-8"))
            return

        if self.inspection_hold and parsed.path == "/healthz":
            # Preserve the original liveness/storage-health contract: an
            # inspection hold must not mask an unwritable persistent root.
            ready = _data_dir_ready(self.data_dir)
            self._reply(
                HTTPStatus.OK if ready else HTTPStatus.SERVICE_UNAVAILABLE,
                json.dumps(
                    {
                        "status": "ok" if ready else "degraded",
                        "version": __version__,
                        "spotify_reconciliation": "inspection_held",
                    },
                    separators=(",", ":"),
                ).encode("utf-8"),
                content_type="application/json",
            )
            return
        if self.inspection_hold and parsed.path == "/admin/spotify/callback":
            self._inspection_locked()
            return

        if parsed.path == "/":
            ready = _data_dir_ready(self.data_dir)
            payload = _operational_status_page(
                ready=ready,
                spotify_state=self._spotify_state(),
                status=self.operational_status,
                inspection_hold=self.inspection_hold,
            )
            self._reply(
                HTTPStatus.OK if ready else HTTPStatus.SERVICE_UNAVAILABLE,
                payload,
            )
            return

        if parsed.path.startswith("/admin/owner-covers/"):
            self._serve_owner_cover(parsed.path)
            return

        if parsed.path.startswith("/admin/covers/"):
            self._serve_bundled_cover(parsed.path)
            return

        if parsed.path == "/admin/settings":
            self._serve_scheduler_settings(parsed.query)
            return

        if parsed.path == "/admin/" and self.managed_admin_service is not None:
            self._serve_managed_admin(parsed.query)
            return

        if parsed.path == "/admin/spotify/callback":
            before = self._spotify_state()
            super().do_GET()
            if before is not AuthorizationState.CONNECTED:
                after = self._spotify_state()
                if after is AuthorizationState.CONNECTED:
                    lifecycle = self.engine_lifecycle
                    if lifecycle is not None:
                        lifecycle.wake()
            return

        super().do_GET()

    def _serve_scheduler_settings(self, query: str) -> None:
        security = self._require_admin()
        if security is None:
            return
        setting = self._scheduler_interval_setting()
        if setting is None:
            self._managed_error(HTTPStatus.SERVICE_UNAVAILABLE, "Scheduler settings unavailable")
            return
        values = urllib.parse.parse_qs(query, keep_blank_values=True).get("notice", [])
        notice = None
        if len(values) == 1 and values[0] in {
            "scheduler-interval-saved",
            "scheduler-interval-uncertain",
        }:
            notice = _ADMIN_NOTICE_MESSAGES.get(values[0])
        self._reply(
            HTTPStatus.OK,
            render_scheduler_settings_page(
                setting,
                csrf_token=security.issue_csrf_token(),
                inspection_hold=self.inspection_hold,
                lan_mode=self._is_lan_admin_mode(),
                notice=notice,
            ),
        )

    def _handle_scheduler_interval(self) -> None:
        security = self._require_admin()
        if security is None:
            return
        config = self.scheduler_interval_config
        if config is None:
            self._managed_error(HTTPStatus.SERVICE_UNAVAILABLE, "Scheduler settings unavailable")
            return
        try:
            if self.path != "/admin/scheduler/interval":
                raise ValueError
            form = self._read_form()
            if set(form) != {"csrf_token", "interval_seconds"}:
                raise ValueError
            token = single_form_value(form, "csrf_token")
            seconds = parse_interval_seconds(single_form_value(form, "interval_seconds"))
        except ValueError:
            self._managed_error(HTTPStatus.BAD_REQUEST, "Invalid scheduler interval")
            return
        if not token.isascii() or not security.consume_csrf_token(token):
            self._managed_error(HTTPStatus.FORBIDDEN, "Administration form validation failed")
            return
        try:
            durable = config.save(seconds)
        except SchedulerIntervalError:
            self._managed_error(
                HTTPStatus.CONFLICT, "Scheduler interval save could not be confirmed; inspect state"
            )
            return
        lifecycle = self.engine_lifecycle
        if lifecycle is not None:
            lifecycle.set_interval(config.setting.interval)
        self._admin_diagnostics().emit(
            occurred_at=datetime.now(UTC),
            severity=DiagnosticSeverity.INFO if durable else DiagnosticSeverity.WARNING,
            component="admin",
            event_name="scheduler_interval_saved",
            details={"interval_seconds": seconds, "outcome": "applied"},
        )
        notice = "scheduler-interval-saved" if durable else "scheduler-interval-uncertain"
        self._reply(
            HTTPStatus.SEE_OTHER,
            b"",
            extra_headers={"Location": f"/admin/settings?notice={notice}"},
        )

    def _serve_managed_admin(self, query: str = "") -> None:
        security = self._require_admin()
        if security is None:
            return
        service = self.managed_admin_service
        if service is None:
            self._reply(
                HTTPStatus.NOT_FOUND,
                tr("Not found").encode("utf-8"),
                content_type="text/plain; charset=utf-8",
            )
            return
        synchronization = self.configuration_synchronization
        try:
            if synchronization is None:
                snapshot = service.snapshot(readonly=self.inspection_hold)
                state = (
                    service.store.load_readonly() if self.inspection_hold else service.store.load()
                )
            else:
                with synchronization.hold():
                    snapshot = service.snapshot(readonly=self.inspection_hold)
                    state = (
                        service.store.load_readonly()
                        if self.inspection_hold
                        else service.store.load()
                    )
            effective_sources(service.catalog, state)
        except ManagedStateError, OSError:
            self._reply(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                tr("Managed playlist state could not be loaded safely").encode("utf-8"),
                content_type="text/plain; charset=utf-8",
            )
            return
        status = self.operational_status
        last_cycle = None if status is None else status.snapshot().last_cycle
        notice_values = urllib.parse.parse_qs(query, keep_blank_values=True).get("notice", [])
        notice = _ADMIN_NOTICE_MESSAGES.get(notice_values[0]) if len(notice_values) == 1 else None
        overflows = None
        overflow_load_failed = False
        if self.playlist_overflow_store is not None:
            try:
                overflows = self.playlist_overflow_store.playlist_overflows()
            except PersistenceError:
                overflow_load_failed = True
        payload = render_managed_admin_page(
            snapshot=snapshot,
            catalog=service.catalog,
            spotify_state=self._spotify_state(),
            csrf_token=security.issue_csrf_token(),
            last_cycle=last_cycle,
            playlist_overflows=overflows,
            overflow_load_failed=overflow_load_failed,
            lan_mode=self._is_lan_admin_mode(),
            notice=notice,
            state=state,
            inspection_hold=self.inspection_hold,
            owner_catalog_editable=isinstance(service.store, ForwardOnlyManagedStateStore),
        )
        self._reply(HTTPStatus.OK, payload)

    def _serve_bundled_cover(self, path: str) -> None:
        if self._require_admin() is None:
            return
        prefix = "/admin/covers/"
        filename = urllib.parse.unquote(path[len(prefix) :])
        if not filename.endswith(".jpg") or "/" in filename or "\\" in filename:
            self._reply(
                HTTPStatus.NOT_FOUND,
                tr("Not found").encode("utf-8"),
                content_type="text/plain; charset=utf-8",
            )
            return
        cover_id = filename[:-4]
        allowed = {template.cover_id for template in BUILTIN_CATALOG.playlists}
        if self.managed_admin_service is not None:
            allowed.update(item.cover_id for item in self.managed_admin_service.catalog.playlists)
        allowed.add(CUSTOM_DEFAULT_COVER_ID)
        if cover_id not in allowed:
            self._reply(
                HTTPStatus.NOT_FOUND,
                tr("Not found").encode("utf-8"),
                content_type="text/plain; charset=utf-8",
            )
            return
        try:
            owned = MigratedCoverAssets(self.data_dir).load(cover_id)
        except MigratedCoverError:
            self._reply(
                HTTPStatus.INTERNAL_SERVER_ERROR, tr("Persisted cover is invalid").encode("utf-8")
            )
            return
        if owned is not None:
            self._reply(HTTPStatus.OK, owned[0], content_type="image/jpeg")
            return
        cover_path = _bundled_cover_path(filename)
        if cover_path is None:
            self._reply(
                HTTPStatus.NOT_FOUND,
                tr("Not found").encode("utf-8"),
                content_type="text/plain; charset=utf-8",
            )
            return
        try:
            payload = cover_path.read_bytes()
        except OSError:
            self._reply(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                tr("Cover could not be read").encode("utf-8"),
                content_type="text/plain; charset=utf-8",
            )
            return
        self._reply(HTTPStatus.OK, payload, content_type="image/jpeg")

    def _serve_owner_cover(self, path: str) -> None:
        if self._require_admin() is None:
            return
        prefix = "/admin/owner-covers/"
        filename = urllib.parse.unquote(path[len(prefix) :])
        if not filename.endswith(".jpg"):
            self._reply(HTTPStatus.NOT_FOUND, tr("Not found").encode("utf-8"))
            return
        cover_id = filename[:-4]
        if not is_uploaded_cover_id(cover_id):
            self._reply(HTTPStatus.NOT_FOUND, tr("Not found").encode("utf-8"))
            return
        try:
            jpeg = CustomCoverAssetStore(self.data_dir / "custom-covers").load(cover_id)
        except CustomCoverAssetError:
            self._reply(HTTPStatus.NOT_FOUND, tr("Custom cover unavailable").encode("utf-8"))
            return
        self._reply(
            HTTPStatus.OK,
            jpeg,
            content_type="image/jpeg",
            extra_headers={
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    def _handle_owner_cover_upload(self) -> None:
        security = self._require_admin()
        if security is None:
            return
        service = self.managed_admin_service
        synchronization = self.configuration_synchronization
        if service is None or synchronization is None:
            self._reply(
                HTTPStatus.SERVICE_UNAVAILABLE, tr("Cover upload unavailable").encode("utf-8")
            )
            return
        try:
            if self.headers.get("Transfer-Encoding") is not None:
                raise CoverUploadRequestError("Chunked image uploads are not supported")
            raw_length = self.headers.get("Content-Length", "")
            if not raw_length.isascii() or not raw_length.isdecimal():
                raise CoverUploadRequestError("Missing or invalid upload content length")
            length = int(raw_length)
            if not 0 < length <= MAX_MULTIPART_BYTES:
                raise CoverUploadRequestError("Image upload request exceeds 2 MiB")
            content_type = self.headers.get("Content-Type", "")
            raw_body = self.rfile.read(length)
            if len(raw_body) != length:
                raise CoverUploadRequestError("Incomplete image upload")
            token, target_kind, target_id, image = parse_owner_cover_multipart(
                content_type, raw_body
            )
        except CoverUploadRequestError as exc:
            self._reply(HTTPStatus.BAD_REQUEST, tr(str(exc)).encode("utf-8"))
            return
        if not security.consume_csrf_token(token):
            self._reply(
                HTTPStatus.FORBIDDEN, tr("Administration form validation failed").encode("utf-8")
            )
            return
        try:
            with synchronization.hold():
                store = CustomCoverAssetStore(self.data_dir / "custom-covers")
                new_cover_id = store.save(image)
                service.select_uploaded_cover(
                    target_kind=target_kind,
                    target_id=target_id,
                    cover_id=new_cover_id,
                )
        except CustomCoverAssetError as exc:
            self._reply(HTTPStatus.BAD_REQUEST, tr(str(exc)).encode("utf-8"))
            return
        except ManagedAdminError as exc:
            self._managed_error(HTTPStatus.CONFLICT, str(exc))
            return
        except ManagedStateError, OSError:
            self._managed_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                "Could not persist the selected custom cover",
            )
            return
        self._reply(
            HTTPStatus.SEE_OTHER,
            b"",
            extra_headers={"Location": "/admin/?notice=owner-cover-uploaded"},
        )

    def _handle_managed_post(self, path: str) -> None:
        security = self._require_admin()
        if security is None:
            return
        service = self.managed_admin_service
        synchronization = self.configuration_synchronization
        lifecycle = self.engine_lifecycle
        local_paths = {
            "/admin/playlists/templates/ordering",
            "/admin/playlists/templates/create",
            "/admin/playlists/templates/from-example",
            "/admin/playlists/templates/update",
            "/admin/playlists/templates/owner/update",
            "/admin/playlists/templates/owner/delete",
            "/admin/playlists/templates/delete",
            "/admin/playlists/templates/quarantine/discard",
        }
        if (
            service is None
            or synchronization is None
            or (lifecycle is None and path not in local_paths)
        ):
            self._reply(
                HTTPStatus.SERVICE_UNAVAILABLE,
                tr("Managed playlist administration is not available").encode("utf-8"),
                content_type="text/plain; charset=utf-8",
            )
            return
        try:
            form = self._read_form()
        except ValueError as exc:
            self._reply(
                HTTPStatus.BAD_REQUEST,
                tr(str(exc)).encode("utf-8"),
                content_type="text/plain; charset=utf-8",
            )
            return
        csrf_values = form.get("csrf_token", [])
        if len(csrf_values) != 1 or not security.consume_csrf_token(csrf_values[0]):
            self._reply(
                HTTPStatus.FORBIDDEN,
                tr("Administration form validation failed").encode("utf-8"),
                content_type="text/plain; charset=utf-8",
            )
            return

        playlist_id_for_event: str | None = None
        try:
            if path == "/admin/playlists/sync":
                with synchronization.hold():
                    playlist_id = playlist_id_from_form(form)
                    if not any(
                        playlist.id == playlist_id for playlist in service.snapshot().managed
                    ):
                        raise ManagedAdminError(f"unknown managed playlist: {playlist_id}")
                playlist_id_for_event = str(playlist_id)
                # HTTPServer serves admin requests serially. Validate immutable managed state
                # under the configuration lock, then keep Spotify I/O outside that lock so a
                # slow metadata/cover request cannot delay an engine cycle.
                metadata_outcome = self._sync_managed_playlist(service, form)
                self._emit_admin_spotify_sync_events(
                    playlist_id=playlist_id_for_event,
                    metadata_error=None,
                    cover_error=None,
                    metadata_outcome=metadata_outcome,
                )
            elif path == "/admin/playlists/templates/ordering":
                with synchronization.hold():
                    playlist_id_for_event = self._save_playlist_ordering(service, form, "draft")
                self._emit_admin_configuration_event(
                    event_name="admin_local_template_changed",
                    playlist_id=playlist_id_for_event,
                    next_state="draft",
                )
            elif path in {
                "/admin/playlists/templates/create",
                "/admin/playlists/templates/from-example",
                "/admin/playlists/templates/update",
                "/admin/playlists/templates/owner/update",
                "/admin/playlists/templates/owner/delete",
                "/admin/playlists/templates/delete",
                "/admin/playlists/templates/quarantine/discard",
            }:
                # A template draft is local configuration only. Do not touch Spotify,
                # auth tokens, lifecycle scheduling or playlist reconciliation.
                with synchronization.hold():
                    playlist_id_for_event = self._handle_local_template_form(service, form, path)
                self._emit_admin_configuration_event(
                    event_name="admin_local_template_changed",
                    playlist_id=playlist_id_for_event,
                    next_state="deleted" if path.endswith("/delete") else "draft",
                )
            elif path in {"/admin/provisioning/adopt", "/admin/provisioning/clear"}:
                with synchronization.hold():
                    if path == "/admin/provisioning/adopt":
                        auth = self.managed_admin_auth
                        if auth is None:
                            raise ManagedAdminError("Spotify authorization is required to adopt")
                        playlist_id_for_event = str(
                            service.adopt_uncertain_provisioning(
                                single_form_value(form, "destination_id"),
                                access_token=auth.get_access_token(),
                            ).id
                        )
                        event_name = "admin_playlist_adopted"
                        next_state = "enabled"
                    else:
                        service.clear_uncertain_provisioning()
                        playlist_id_for_event = "provisioning"
                        event_name = "admin_playlist_provisioning_cleared"
                        next_state = "cleared"
                    configured = any(playlist.enabled for playlist in service.snapshot().managed)
                assert lifecycle is not None
                lifecycle.reconcile(configured=configured)
                self._emit_admin_configuration_event(
                    event_name=event_name,
                    playlist_id=playlist_id_for_event,
                    next_state=next_state,
                )
            else:
                with synchronization.hold():
                    if path == "/admin/playlists/activate":
                        playlist_id_for_event = self._activate_managed_playlist(service, form)
                        event_name = "admin_playlist_activated"
                        next_state = "enabled"
                    elif path == "/admin/playlists/relink":
                        playlist_id_for_event = self._relink_imported_playlist(service, form)
                        event_name = "admin_playlist_relinked"
                        next_state = "disabled"
                    elif path == "/admin/playlists/ordering":
                        playlist_id_for_event = self._save_playlist_ordering(
                            service, form, "managed"
                        )
                        event_name = "admin_playlist_updated"
                        next_state = "ordering"
                    elif path == "/admin/playlists/update":
                        playlist_id_for_event, enabled = self._update_managed_playlist(
                            service, form
                        )
                        event_name = "admin_playlist_updated"
                        next_state = "enabled" if enabled else "disabled"
                    else:
                        playlist_id_for_event = str(playlist_id_from_form(form))
                        service.stop_managing(playlist_id_for_event)
                        event_name = "admin_playlist_stopped"
                        next_state = "stopped"
                    configured = any(playlist.enabled for playlist in service.snapshot().managed)
                assert lifecycle is not None
                lifecycle.reconcile(configured=configured)
                self._emit_admin_configuration_event(
                    event_name=event_name,
                    playlist_id=playlist_id_for_event,
                    next_state=next_state,
                )
        except ManagedStateError:
            self._managed_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                "Managed playlist state could not be changed safely",
            )
            return
        except ValueError as exc:
            self._managed_error(HTTPStatus.BAD_REQUEST, str(exc))
            return
        except SpotifyPlaylistSyncError as exc:
            if playlist_id_for_event is not None:
                self._emit_admin_spotify_sync_events(
                    playlist_id=playlist_id_for_event,
                    metadata_error=exc.metadata_error,
                    cover_error=exc.cover_error,
                    metadata_outcome=exc.metadata_outcome,
                )
            self._managed_error(HTTPStatus.BAD_GATEWAY, str(exc))
            return
        except ManagedAdminError as exc:
            self._managed_error(HTTPStatus.CONFLICT, str(exc))
            return
        except SpotifyRateLimitBackoffActive:
            self._managed_error(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "Spotify Web API cooldown is active; retry after the displayed deadline",
            )
            return
        except SpotifyRateLimitStateUnavailable:
            self._managed_error(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "Spotify Web API cooldown state is unavailable; no request was sent",
            )
            return
        except SpotifyAuthError:
            self._managed_error(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "Spotify authorization is unavailable; reconnect Spotify and retry",
            )
            return
        except SpotifyApiError, SpotifyTransportError:
            self._managed_error(
                HTTPStatus.BAD_GATEWAY,
                "Spotify could not apply the playlist change; local state was preserved",
            )
            return
        except OSError, RuntimeError:
            self._managed_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                "Managed playlist state could not be changed safely",
            )
            return

        notice_key = _ADMIN_POST_NOTICE_KEYS[path]
        if path == "/admin/playlists/activate" and service.last_initial_cover_error is not None:
            notice_key = "playlist-activated-cover-pending"
        location = f"/admin/?notice={notice_key}"
        self._reply(
            HTTPStatus.SEE_OTHER,
            b"",
            extra_headers={"Location": location},
        )

    @staticmethod
    def _save_playlist_ordering(
        service: ManagedAdminService, form: Mapping[str, list[str]], kind: str
    ) -> str:
        if (
            set(form) - {"csrf_token", "target_id", "ordering", "ack_schema"}
            or any(len(values) != 1 for values in form.values())
            or form.get("ack_schema", ["0"]) not in (["0"], ["1"])
        ):
            raise ValueError("Invalid playlist ordering form")
        target_id = single_form_value(form, "target_id")
        raw = single_form_value(form, "ordering")
        ordering = None if raw == "inherit" else OrderingPolicy(raw)
        service.set_ordering(
            kind, target_id, ordering, confirm_schema=form.get("ack_schema") == ["1"]
        )
        return target_id

    def _handle_local_template_form(
        self,
        service: ManagedAdminService,
        form: Mapping[str, list[str]],
        path: str,
    ) -> str:
        """Local-only custom template mutation behind existing auth/CSRF/lock."""
        if path == "/admin/playlists/templates/owner/delete":
            if set(form) != {
                "csrf_token",
                "template_id",
                "template_digest",
                "confirm_owner_delete",
            }:
                raise ValueError("Invalid owner template deletion form")
            template_id = single_form_value(form, "template_id")
            service.delete_owner_template(
                template_id,
                fingerprint=single_form_value(form, "template_digest"),
                confirmed=form.get("confirm_owner_delete", []) == ["1"],
            )
            return template_id
        if path == "/admin/playlists/templates/owner/update":
            allowed = {
                "csrf_token",
                "template_id",
                "template_digest",
                "display_name",
                "description",
                "retention_hours",
                "max_episodes",
                "min_duration_seconds",
                "max_duration_seconds",
            }
            if set(form) != allowed:
                raise ValueError("Invalid owner template form")
            template_id = single_form_value(form, "template_id")
            service.update_owner_template_metadata(
                template_id,
                fingerprint=single_form_value(form, "template_digest"),
                display_name=single_form_value(form, "display_name"),
                description=single_form_value(form, "description", required=False),
                retention_hours=int(single_form_value(form, "retention_hours")),
                max_episodes=int(single_form_value(form, "max_episodes")),
                min_duration_seconds=int(single_form_value(form, "min_duration_seconds")),
                max_duration_seconds=int(single_form_value(form, "max_duration_seconds")),
            )
            return template_id
        if path == "/admin/playlists/templates/from-example":
            draft = service.create_from_example(single_form_value(form, "example_id"))
            return str(draft.id)
        if path == "/admin/playlists/templates/delete":
            template_id = single_form_value(form, "template_id")
            service.delete_local_template(template_id)
            return template_id
        if path == "/admin/playlists/templates/quarantine/discard":
            if form.get("backup_confirmed", []) != ["1"]:
                raise ValueError("Verified local backup confirmation is required")
            raw_index = single_form_value(form, "quarantine_index")
            if not raw_index.isascii() or not raw_index.isdecimal():
                raise ValueError("Invalid quarantined draft index")
            service.discard_quarantined_template(
                int(raw_index),
                single_form_value(form, "quarantine_fingerprint"),
                backup_confirmed=True,
            )
            return "quarantine"

        minimum = duration_minutes_from_form(form, "min")
        maximum = duration_minutes_from_form(form, "max")
        if minimum is None or maximum is None:
            raise ValueError("both duration bounds are required")
        name = single_form_value(form, "display_name")
        description = single_form_value(form, "description", required=False)
        cover = single_form_value(form, "cover_id")
        retention = int(single_form_value(form, "retention_hours"))
        max_episodes = int(single_form_value(form, "max_episodes"))
        langs = single_form_value(form, "language_tags", required=False)
        countries = single_form_value(form, "country_codes", required=False)
        selected_sources = form.get("source_id", [])
        language_tags = tuple(part.strip() for part in langs.split(",") if part.strip())
        country_codes = tuple(part.strip() for part in countries.split(",") if part.strip())
        if path == "/admin/playlists/templates/create":
            draft = service.create_local_template(
                display_name=name,
                description=description,
                cover_id=cover,
                source_ids=selected_sources,
                retention_hours=retention,
                max_episodes=max_episodes,
                min_duration_minutes=minimum,
                max_duration_minutes=maximum,
                languages=language_tags,
                countries=country_codes,
            )
            return str(draft.id)
        hidden_values = form.get("hidden", [])
        if hidden_values not in ([], ["1"]):
            raise ValueError("hidden must be omitted or set exactly once")
        draft = service.update_local_template(
            single_form_value(form, "template_id"),
            display_name=name,
            description=description,
            cover_id=cover,
            source_ids=selected_sources,
            retention_hours=retention,
            max_episodes=max_episodes,
            min_duration_minutes=minimum,
            max_duration_minutes=maximum,
            languages=language_tags,
            countries=country_codes,
            hidden=bool(hidden_values),
        )
        return str(draft.id)

    def _relink_imported_playlist(
        self,
        service: ManagedAdminService,
        form: Mapping[str, list[str]],
    ) -> str:
        if set(form) != {
            "csrf_token",
            "template_id",
            "destination_id",
            "confirm_existing",
        } or form.get("confirm_existing") != ["1"]:
            raise ValueError("Relinking requires an explicit, complete confirmation")
        auth = self.managed_admin_auth
        if auth is None:
            raise ManagedAdminError("Spotify authorization is required to verify ownership")
        result = service.relink_imported_destination(
            template_id=single_form_value(form, "template_id"),
            destination_id=single_form_value(form, "destination_id"),
            access_token=auth.get_access_token(),
            confirm_existing=True,
        )
        return str(result.id)

    def _activate_managed_playlist(
        self,
        service: ManagedAdminService,
        form: Mapping[str, list[str]],
    ) -> str:
        confirm_imported_new = form.get("confirm_imported_new") == ["1"]
        service.check_activation_allowed(
            single_form_value(form, "template_id"),
            confirm_imported_new=confirm_imported_new,
        )
        auth = self.managed_admin_auth
        if auth is None:
            raise ManagedAdminError("Spotify authorization is required to create a playlist")
        access_token = auth.get_access_token()
        managed = service.activate(
            template_id=single_form_value(form, "template_id"),
            display_name=single_form_value(form, "display_name"),
            description=single_form_value(form, "description", required=False),
            cover_id=single_form_value(form, "cover_id"),
            source_ids=form.get("source_id", []),
            access_token=access_token,
            min_duration_minutes=duration_minutes_from_form(form, "min"),
            max_duration_minutes=duration_minutes_from_form(form, "max"),
            confirm_imported_new=confirm_imported_new,
        )
        return str(managed.id)

    def _update_managed_playlist(
        self,
        service: ManagedAdminService,
        form: Mapping[str, list[str]],
    ) -> tuple[str, bool]:
        playlist_id = playlist_id_from_form(form)
        name = single_form_value(form, "display_name")
        description = single_form_value(form, "description", required=False)
        cover_id = single_form_value(form, "cover_id")
        enabled_values = form.get("enabled", [])
        if enabled_values not in ([], ["1"]):
            raise ValueError("enabled must be omitted or set exactly once")
        enabled = bool(enabled_values)

        updated = service.update(
            playlist_id,
            display_name=name,
            description=description,
            cover_id=cover_id,
            source_ids=form.get("source_id", []),
            enabled=enabled,
            access_token=None,
            min_duration_minutes=duration_minutes_from_form(form, "min"),
            max_duration_minutes=duration_minutes_from_form(form, "max"),
        )
        return str(updated.id), updated.enabled

    def _sync_managed_playlist(
        self,
        service: ManagedAdminService,
        form: Mapping[str, list[str]],
    ) -> SpotifyMetadataSyncOutcome:
        auth = self.managed_admin_auth
        if auth is None:
            raise ManagedAdminError("Spotify must be connected to apply metadata and cover")
        result = service.sync_spotify_metadata_and_cover(
            playlist_id_from_form(form),
            access_token=auth.get_access_token(),
        )
        return result.metadata_outcome

    def _emit_admin_configuration_event(
        self,
        *,
        event_name: str,
        playlist_id: str,
        next_state: str,
    ) -> None:
        self._admin_diagnostics().emit(
            occurred_at=datetime.now(UTC),
            severity=DiagnosticSeverity.INFO,
            component="admin",
            event_name=event_name,
            playlist_id=playlist_id,
            details={
                "operation": "playlist_configuration",
                "outcome": "applied",
                "next_state": next_state,
            },
        )

    def _emit_admin_spotify_sync_events(
        self,
        *,
        playlist_id: str,
        metadata_error: str | None,
        cover_error: str | None,
        metadata_outcome: SpotifyMetadataSyncOutcome | None,
    ) -> None:
        diagnostics = self._admin_diagnostics()
        for operation, error in (
            ("playlist_metadata", metadata_error),
            ("playlist_cover_upload", cover_error),
        ):
            details: dict[str, str | int] = {
                "operation": operation,
                "outcome": "applied" if error is None else "failed",
            }
            if operation == "playlist_metadata" and metadata_outcome is not None:
                details["metadata_outcome"] = metadata_outcome.value
            if error is not None:
                if error.startswith("HTTP ") and error[5:].isdigit():
                    details["failure_class"] = "api_error"
                    details["http_status"] = int(error[5:])
                elif error == "network error":
                    details["failure_class"] = "transport_error"
                else:
                    details["failure_class"] = "configuration_error"
            diagnostics.emit(
                occurred_at=datetime.now(UTC),
                severity=(DiagnosticSeverity.INFO if error is None else DiagnosticSeverity.WARNING),
                component="admin",
                event_name="admin_spotify_operation_completed",
                playlist_id=playlist_id,
                details=details,
            )

    def _admin_diagnostics(self) -> OperationalDiagnostics:
        diagnostics = self.operational_diagnostics
        if diagnostics is not None:
            return diagnostics
        return OperationalDiagnostics(self.diagnostic_store)

    def _managed_error(self, status: HTTPStatus, message: str) -> None:
        payload = (
            f"<!doctype html><html lang='{current_language()}'><meta charset='utf-8'>"
            f"<title>{tr('Administration error')}</title>"
            f"<p>{html.escape(tr(message))}</p>"
            f"<p><a href='/admin/'>{tr('Return to administration')}</a></p></html>"
        ).encode()
        self._reply(status, payload)


def serve(
    *,
    host: str = DEFAULT_HEALTH_HOST,
    port: int = DEFAULT_HEALTH_PORT,
    data_dir: Path = DEFAULT_DATA_DIR,
    stop_event: threading.Event | None = None,
    environ: Mapping[str, str] | None = None,
    interval: timedelta | None = None,
    handler_type: type[OperationalHealthHandler] = OperationalHealthHandler,
) -> int:
    """Run HTTP, OAuth and the production engine scheduler in one durable process."""
    env = os.environ if environ is None else environ
    stopped = stop_event if stop_event is not None else threading.Event()
    _reject_obsolete_configuration(data_dir, env)
    # Reject invalid inspection settings before any initialization writes.
    inspect_requested = inspection_requested(env)
    # Validate the v11 authority or initialize a pristine root before any
    # SQLite, OAuth, provisioning or inspection writes. No automatic migration.
    data_dir.mkdir(parents=True, exist_ok=True)
    try:
        open_managed_state_store(data_dir)
    except ManagedStateError as exc:
        raise RuntimeError(
            "installation identity/configuration is ambiguous; valid v11 is required. "
            "Use the documented bridge for pre-v11 installations."
        ) from exc
    # The durable inspection fence still precedes provider reconciliation.
    inspection_hold = startup_gate(data_dir, requested=inspect_requested)
    scheduler_interval_config = _load_scheduler_interval(data_dir, env, override=interval)
    scheduler_interval = scheduler_interval_config.setting.interval
    database_path = initialize_runtime_storage(data_dir)
    store = SQLiteStore(database_path)
    diagnostic_candidate = DiagnosticEventStore(database_path)
    try:
        diagnostic_candidate.initialize()
    except PersistenceError:
        diagnostic_store: DiagnosticEventStore | None = None
    else:
        diagnostic_store = diagnostic_candidate
    diagnostics = OperationalDiagnostics(diagnostic_store)
    request_metrics = SpotifyRequestMetrics(database_path)
    request_metrics.initialize()
    if diagnostic_store is None:
        diagnostics.emit(
            occurred_at=datetime.now(UTC),
            severity=DiagnosticSeverity.ERROR,
            component="diagnostics",
            event_name="diagnostic_store_unavailable",
            details={"phase": "persistence"},
        )

    admin_security, spotify_auth = build_engine_runtime_auth(data_dir, environ=env)
    if spotify_auth is not None:
        spotify_auth.set_request_metrics(request_metrics)
    rate_limit_journal = SpotifyRateLimitJournal(store)
    config = _load_runtime_config(data_dir, env)
    managed_admin_service = _build_managed_admin_service(
        data_dir,
        spotify_auth=spotify_auth,
        request_metrics=request_metrics,
        rate_limit_journal=rate_limit_journal,
    )
    if managed_admin_service is not None and not inspection_hold:
        finalized = managed_admin_service.finalize_known_provisioning()
        if finalized is not None:
            config = _load_runtime_config(data_dir, env)
    configured = config is not None
    if configured and spotify_auth is None and not inspection_hold:
        raise RuntimeError(
            "engine configuration requires production Spotify authorization settings "
            "or explicit LAN development authorization"
        )

    auth_synchronization = AuthSynchronization()
    configuration_synchronization = ConfigurationSynchronization()
    cycle_synchronization = EngineCycleSynchronization()
    auth_provider = (
        None if spotify_auth is None else _LockedAuthProvider(spotify_auth, auth_synchronization)
    )
    managed_admin_auth = (
        None
        if auth_provider is None
        else SpotifyRateLimitGuardAuth(
            auth_provider,
            rate_limit_journal,
            clock=lambda: datetime.now(UTC),
            diagnostics=diagnostics,
        )
    )
    lifecycle: EngineLifecycleController | None = None
    if auth_provider is not None:
        detector_journal = PublicDetectorJournal(store)
        first_journal = SpotifyFirstJournal(store)
        try:
            detector_journal.initialize()
            first_journal.initialize()
        except PersistenceError as exc:
            raise RuntimeError("Spotify-first runtime state could not be initialized") from exc

        public_detector = PublicDetector(
            detector_journal,
            diagnostics,
            client=PublicShowClient(metrics=request_metrics),
        )
        base_runner = ReloadingEngineCycleRunner(
            data_dir,
            env,
            store,
            auth_provider,
            public_detector,
            detector_journal,
            first_journal,
            configuration_synchronization,
            request_metrics=request_metrics,
            source_inactivity=_spotify_inactivity(env),
            cycle_synchronization=cycle_synchronization,
        )
        runner = InstrumentedEngineCycleRunner(base_runner, diagnostics)
        lifecycle = EngineLifecycleController(
            runner,
            interval=scheduler_interval,
            diagnostics=diagnostics,
            process_stop_event=stopped,
        )
        if inspection_hold:
            lifecycle.hold_for_inspection()
        status: OperationalStatus = lifecycle.status
    else:
        status = _MutableOperationalStatus(configured=configured)

    handler_type.data_dir = data_dir
    handler_type.admin_security = admin_security
    handler_type.spotify_auth = spotify_auth
    handler_type.operational_status = status
    handler_type.engine_lifecycle = lifecycle
    handler_type.scheduler_interval_config = scheduler_interval_config
    handler_type.auth_synchronization = auth_synchronization
    handler_type.configuration_synchronization = configuration_synchronization
    handler_type.managed_admin_service = managed_admin_service
    handler_type.managed_admin_auth = managed_admin_auth
    handler_type.source_admin_service = (
        None
        if managed_admin_service is None or auth_provider is None
        else SourceAdminService(
            managed_admin_service.store,
            configuration_synchronization,
            auth_provider,
            rate_limit_journal,
            request_metrics,
            first_journal=first_journal,
            detector_journal=detector_journal,
            cycle_synchronization=cycle_synchronization,
            provisioning_journal=managed_admin_service.provisioning_journal,
            catalog=managed_admin_service.store.catalog,
        )
    )
    handler_type.source_audit_jobs = SourceAuditJobs()
    handler_type.diagnostic_store = diagnostic_store
    handler_type.playlist_overflow_store = store
    handler_type.operational_diagnostics = diagnostics
    handler_type.spotify_request_metrics = request_metrics
    handler_type.inspection_hold = inspection_hold
    server = HTTPServer((host, port), handler_type)
    server.timeout = 0.5

    def request_stop(signum: int, frame: FrameType | None) -> None:
        del signum, frame
        # A Python signal handler runs on the main thread and can interrupt
        # logging or a held lifecycle lock. Only flip the shared stop event:
        # the scheduler checks it directly, including while idle (<=250 ms).
        # Do not call lifecycle.wake(), which can emit SQLite diagnostics.
        stopped.set()

    handlers_installed = (
        stop_event is None and threading.current_thread() is threading.main_thread()
    )
    previous_sigterm = signal.getsignal(signal.SIGTERM)
    previous_sigint = signal.getsignal(signal.SIGINT)
    if handlers_installed:
        signal.signal(signal.SIGTERM, request_stop)
        signal.signal(signal.SIGINT, request_stop)

    diagnostics.emit(
        occurred_at=datetime.now(UTC),
        severity=DiagnosticSeverity.INFO,
        component="runtime",
        event_name="runtime_ready",
        details={"next_state": "running"},
    )
    try:
        if lifecycle is not None:
            with configuration_synchronization.hold():
                lifecycle.reconcile(configured=configured)
        while not stopped.is_set():
            server.handle_request()
    finally:
        shutdown_complete = True
        diagnostics.emit(
            occurred_at=datetime.now(UTC),
            severity=DiagnosticSeverity.INFO,
            component="runtime",
            event_name="runtime_stopping",
            details={"next_state": "stopped"},
        )
        stopped.set()
        server.server_close()
        if handler_type.source_audit_jobs is not None:
            handler_type.source_audit_jobs.close()
            handler_type.source_audit_jobs = None
        if lifecycle is not None:
            shutdown_complete = lifecycle.shutdown() is not False
        handler_type.engine_lifecycle = None
        handler_type.scheduler_interval_config = None
        handler_type.auth_synchronization = None
        handler_type.configuration_synchronization = None
        handler_type.managed_admin_service = None
        handler_type.managed_admin_auth = None
        handler_type.source_admin_service = None
        handler_type.diagnostic_store = None
        handler_type.playlist_overflow_store = None
        handler_type.spotify_request_metrics = None
        handler_type.inspection_hold = False
        if handlers_installed:
            signal.signal(signal.SIGTERM, previous_sigterm)
            signal.signal(signal.SIGINT, previous_sigint)
        diagnostics.emit(
            occurred_at=datetime.now(UTC),
            severity=(DiagnosticSeverity.INFO if shutdown_complete else DiagnosticSeverity.WARNING),
            component="runtime",
            event_name=("runtime_stopped" if shutdown_complete else "runtime_shutdown_incomplete"),
            details=(
                {"next_state": "stopped"}
                if shutdown_complete
                else {
                    "phase": "scheduler",
                    "cycle_in_progress": (
                        lifecycle is not None and lifecycle.status.snapshot().running
                    ),
                }
            ),
        )
    # A scheduler that outlives the bounded drain may still have an
    # unconfirmed provider mutation. Do not report a successful process exit
    # to the container supervisor when the stop was incomplete.
    return 0 if shutdown_complete else 1


def _build_managed_admin_service(
    data_dir: Path,
    *,
    spotify_auth: SpotifyAuthService | None,
    request_metrics: SpotifyRequestMetrics | None = None,
    rate_limit_journal: SpotifyRateLimitJournal | None = None,
) -> ManagedAdminService:
    # Local drafts and example selection do not require Spotify OAuth.
    del spotify_auth

    def client_factory(access_token: str) -> PlaylistProvisioningClient:
        client = SpotifyClient(access_token=access_token, metrics=request_metrics)
        if rate_limit_journal is None:
            return client
        return SpotifyRateLimitGuardClient(
            client,
            rate_limit_journal,
            clock=lambda: datetime.now(UTC),
        )

    owner_covers = CustomCoverAssetStore(data_dir / "custom-covers")

    def cover_loader(cover_id: str) -> bytes:
        if is_uploaded_cover_id(cover_id):
            return owner_covers.load(cover_id)
        persisted = MigratedCoverAssets(data_dir).load(cover_id)
        if persisted is not None:
            return persisted[0]
        return _load_bundled_cover(cover_id)

    store = open_managed_state_store(data_dir)
    return ManagedAdminService(
        store,
        catalog=store.catalog,
        client_factory=client_factory,
        cover_loader=cover_loader,
        cover_installer=owner_covers.install_canonical,
    )


def _load_bundled_cover(cover_id: str) -> bytes:
    cover_path = _bundled_cover_path(f"{cover_id}.jpg")
    if cover_path is None:
        raise FileNotFoundError("bundled playlist cover is unavailable")
    return cover_path.read_bytes()


def _bundled_cover_path(filename: str) -> Path | None:
    candidates = (
        _BUNDLED_COVER_DIR / filename,
        Path(__file__).resolve().parents[2] / "assets" / "covers" / "spotify" / filename,
    )
    return next((candidate for candidate in candidates if candidate.is_file()), None)


def _load_runtime_config(data_dir: Path, environ: Mapping[str, str]) -> EngineConfig | None:
    return load_effective_config(data_dir, environ)


def _load_scheduler_interval(
    data_dir: Path, environ: Mapping[str, str], *, override: timedelta | None = None
) -> SchedulerIntervalConfiguration:
    store = SchedulerIntervalStore(data_dir)
    saved = store.load()
    if override is not None:
        setting = SchedulerIntervalSetting(override, "override")
    elif saved is not None:
        setting = SchedulerIntervalSetting(timedelta(seconds=saved), "saved")
    else:
        source = "environment" if environ.get(_INTERVAL_SECONDS_ENV, "").strip() else "default"
        setting = SchedulerIntervalSetting(_runtime_interval(environ), source)
    return SchedulerIntervalConfiguration(store, saved_seconds=saved, setting=setting)


def _runtime_interval(environ: Mapping[str, str]) -> timedelta:
    raw = environ.get(_INTERVAL_SECONDS_ENV)
    if raw is None or not raw.strip():
        return DEFAULT_ENGINE_INTERVAL
    try:
        seconds = int(raw)
    except ValueError as exc:
        raise RuntimeError(f"{_INTERVAL_SECONDS_ENV} must be an integer") from exc
    try:
        interval = timedelta(seconds=seconds)
    except OverflowError as exc:
        raise RuntimeError(f"{_INTERVAL_SECONDS_ENV} is too large") from exc
    if interval < _MIN_RUNTIME_INTERVAL:
        raise RuntimeError(f"{_INTERVAL_SECONDS_ENV} must be at least 60 seconds")
    return interval


def _spotify_inactivity(environ: Mapping[str, str]) -> timedelta:
    raw = environ.get(_SPOTIFY_INACTIVITY_HOURS_ENV, "24").strip()
    try:
        hours = int(raw)
    except ValueError as exc:
        raise RuntimeError(f"{_SPOTIFY_INACTIVITY_HOURS_ENV} must be an integer") from exc
    if hours < 1:
        raise RuntimeError(f"{_SPOTIFY_INACTIVITY_HOURS_ENV} must be at least 1")
    return timedelta(hours=hours)


def _operational_status_page(
    *,
    ready: bool,
    spotify_state: AuthorizationState | None,
    status: OperationalStatus | None,
    inspection_hold: bool = False,
) -> bytes:
    snapshot = (
        OperationalStatus(configured=False).snapshot() if status is None else status.snapshot()
    )
    runtime_label = "Ready" if ready else "Degraded"
    storage_label = "Writable" if ready else "Unavailable"
    engine_label = (
        "INSPECTION HOLD - no Spotify reconciliation"
        if inspection_hold
        else _engine_label(snapshot)
    )
    cycle = snapshot.last_cycle
    cycle_result = "Not run yet" if cycle is None else ("Success" if cycle.ok else "Failed")
    cycle_started = "—" if cycle is None else _format_time(cycle.started_at)
    cycle_finished = "—" if cycle is None else _format_time(cycle.finished_at)
    cycle_error = "—" if cycle is None or cycle.error is None else html.escape(cycle.error)
    next_run = "—" if snapshot.next_run_at is None else _format_time(snapshot.next_run_at)
    source_rows = _source_rows(cycle)
    playlist_rows = _playlist_rows(cycle)
    inspection_banner = (
        '<p role="alert"><strong>INSPECTION HOLD ACTIVE:</strong> Spotify reconciliation '
        "is suspended across restarts. HTTP health does not certify readiness. "
        "Release requires a state-hash-confirmed CLI action and a restart.</p>"
        if inspection_hold
        else ""
    )

    document = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>News Bulletin Playlists</title>
  <style>
    body {{ font-family: system-ui, sans-serif; max-width: 72rem; margin: 3rem auto;
           padding: 0 1.25rem; line-height: 1.5; }}
    dl {{ display: grid; grid-template-columns: max-content 1fr; gap: .4rem 1rem; }}
    dt {{ font-weight: 700; }}
    table {{ width: 100%; border-collapse: collapse; margin: 1rem 0 2rem; }}
    th, td {{ text-align: left; vertical-align: top; padding: .45rem .55rem;
              border-bottom: 1px solid #ddd; }}
    code {{ font-family: ui-monospace, monospace; }}
  </style>
</head>
<body>
  <h1>News Bulletin Playlists</h1>
  {inspection_banner}
  <p>This page is read-only. Administrative actions remain isolated under the
     authenticated <code>/admin/</code> surface.</p>
  <dl>
    <dt>Runtime</dt><dd>{runtime_label}</dd>
    <dt>Persistent storage</dt><dd>{storage_label}</dd>
    <dt>Spotify authorization</dt><dd>{authorization_state_label(spotify_state)}</dd>
    <dt>Engine</dt><dd>{engine_label}</dd>
    <dt>Last cycle</dt><dd>{cycle_result}</dd>
    <dt>Cycle start</dt><dd>{cycle_started}</dd>
    <dt>Cycle end</dt><dd>{cycle_finished}</dd>
    <dt>Next run</dt><dd>{next_run}</dd>
    <dt>Cycle error</dt><dd>{cycle_error}</dd>
    <dt>Version</dt><dd><code>{html.escape(__version__)}</code></dd>
  </dl>
  <h2>Sources</h2>
  <table>
    <thead><tr>
      <th>Source</th><th>Result</th><th>Detector</th><th>Detector success</th>
      <th>Catalogue refresh</th><th>Editions</th><th>Error</th>
    </tr></thead>
    <tbody>{source_rows}</tbody>
  </table>
  <h2>Playlists</h2>
  <table>
    <thead><tr>
      <th>Playlist</th><th>Result</th><th>Last success</th><th>Items</th>
      <th>Write</th><th>Error</th>
    </tr></thead>
    <tbody>{playlist_rows}</tbody>
  </table>
</body>
</html>
"""
    return document.encode("utf-8")


def _engine_label(snapshot: OperationalStatusSnapshot) -> str:
    if not snapshot.configured:
        return "Finishing in-flight cycle" if snapshot.running else "Not configured"
    return "Cycle running" if snapshot.running else "Scheduled"


def _source_rows(cycle: EngineCycleResult | None) -> str:
    if cycle is None or not cycle.sources:
        return '<tr><td colspan="7">No source cycle data yet.</td></tr>'
    rows = []
    for source in cycle.sources:
        result = "Success" if source.ok else "Failed"
        detector = (
            "Healthy"
            if source.detector_ok
            else '<a href="/admin/diagnostics">Degraded · inspect diagnostics</a>'
        )
        rows.append(
            "<tr>"
            f"<td><code>{html.escape(str(source.source_id))}</code></td>"
            f"<td>{result}</td>"
            f"<td>{detector}</td>"
            f"<td>{_format_optional_time(source.last_detector_success_at)}</td>"
            f"<td>{_format_optional_time(source.last_catalogue_refresh_at)}</td>"
            f"<td>{source.episode_count} cached / {source.api_request_count} API requests</td>"
            f"<td>{_escape_optional(source.error)}</td>"
            "</tr>"
        )
    return "".join(rows)


def _playlist_rows(cycle: EngineCycleResult | None) -> str:
    if cycle is None or not cycle.playlists:
        return '<tr><td colspan="6">No playlist cycle data yet.</td></tr>'
    rows = []
    for playlist in cycle.playlists:
        applied = "unverified" if playlist.applied_count is None else str(playlist.applied_count)
        explanation: str | None
        if playlist.partial_added_count:
            result = "Degraded — additions only"
            items = "partial / unverified"
            write = f"added {playlist.partial_added_count} (no removals)"
            explanation = "Catalogue incomplete; only verified additions inserted"
        elif playlist.blocked_source_ids:
            result = "Preserved — source blocked"
            items = "not evaluated / unverified"
            write = "preserved"
            blocked = ", ".join(str(source_id) for source_id in playlist.blocked_source_ids)
            reason = playlist.block_reason or "source_blocked"
            explanation = f"Blocked by {blocked} ({reason})"
        else:
            result = "Success" if playlist.ok else "Failed"
            items = f"{playlist.desired_count} desired / {applied} verified"
            write = (
                "—" if playlist.wrote is None else ("updated" if playlist.wrote else "unchanged")
            )
            explanation = playlist.error
        if playlist.overflow is not None:
            warning = playlist_overflow_warning(playlist.overflow)
            explanation = warning if explanation is None else f"{explanation}; {warning}"
        if playlist.overflow_status_unavailable:
            warning = tr("Playlist overflow status unavailable")
            explanation = warning if explanation is None else f"{explanation}; {warning}"
        rows.append(
            "<tr>"
            f"<td><code>{html.escape(str(playlist.playlist_id))}</code></td>"
            f"<td>{result}</td>"
            f"<td>{_format_optional_time(playlist.last_success_at)}</td>"
            f"<td>{items}</td>"
            f"<td>{write}</td>"
            f"<td>{_escape_optional(explanation)}</td>"
            "</tr>"
        )
    return "".join(rows)


def _format_optional_time(value: datetime | None) -> str:
    return "—" if value is None else _format_time(value)


def _format_time(value: datetime) -> str:
    timestamp = value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    return html.escape(timestamp)


def _escape_optional(value: str | None) -> str:
    return "—" if value is None else html.escape(value)
