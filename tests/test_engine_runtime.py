from __future__ import annotations

import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from http.server import HTTPServer
from pathlib import Path
from typing import Any

import pytest

from news_bulletin_playlist import engine_runtime
from news_bulletin_playlist.admin_session import (
    ADMIN_SESSION_COOKIE,
    admin_session_manager_for,
)
from news_bulletin_playlist.catalog import BUILTIN_CATALOG
from news_bulletin_playlist.diagnostics import DiagnosticEventStore
from news_bulletin_playlist.engine import (
    EngineCycleResult,
    OperationalStatus,
    PlaylistCycleOutcome,
    SourceCycleOutcome,
)
from news_bulletin_playlist.engine_runtime import (
    AuthSynchronization,
    OperationalHealthHandler,
    ReloadingEngineCycleRunner,
    _load_runtime_config,
    _operational_status_page,
    _runtime_interval,
    _spotify_inactivity,
    serve,
)
from news_bulletin_playlist.managed_state import (
    MANAGED_STATE_FILENAME,
    ManagedState,
    ManagedStateStore,
    activate_template,
)
from news_bulletin_playlist.models import PlaylistId, SourceId
from news_bulletin_playlist.persistence import SQLiteStore
from news_bulletin_playlist.runtime import AdminSecurity
from news_bulletin_playlist.runtime_diagnostics import OperationalDiagnostics
from news_bulletin_playlist.spotify.auth import (
    PRODUCTION_SCOPES,
    AuthorizationState,
    SpotifyAuthService,
    SpotifyCredentialStore,
    TokenResponse,
)
from news_bulletin_playlist.spotify.first_persistence import SpotifyFirstJournal
from news_bulletin_playlist.spotify.public_detector import (
    PublicDetector,
    PublicDetectorJournal,
)
from news_bulletin_playlist.v11_operational_storage import (
    V11_OPERATIONAL_FILENAME,
    V11OperationalStore,
)

NOW = datetime(2026, 8, 30, 10, 0, tzinfo=UTC)


class _NeverAuth:
    def __init__(self) -> None:
        self.calls = 0

    def get_access_token(self, *, now: datetime | None = None) -> str:
        del now
        self.calls += 1
        raise AssertionError("authorization must not be reached for invalid configuration")


class _WakeTrackingLifecycle:
    def __init__(self) -> None:
        self.wake_calls = 0

    def wake(self) -> None:
        self.wake_calls += 1


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> None:
        del req, fp, code, msg, headers, newurl
        return None


class _SentinelTokenTransport:
    def __init__(self) -> None:
        self.exchange_calls: list[dict[str, str]] = []

    def exchange_code(
        self,
        *,
        client_id: str,
        code: str,
        redirect_uri: str,
        verifier: str,
    ) -> TokenResponse:
        assert client_id == "client-id"
        assert redirect_uri == "https://news.example.test/admin/spotify/callback"
        self.exchange_calls.append({"code": code, "verifier": verifier})
        return TokenResponse(
            access_token="access-token-sentinel",
            expires_in=3600,
            granted_scopes=PRODUCTION_SCOPES,
            refresh_token="refresh-token-sentinel",
        )

    def refresh_token(self, *, client_id: str, refresh_token: str) -> TokenResponse:
        raise AssertionError("refresh must not run in callback regression test")


def _serve_one(server: HTTPServer) -> threading.Thread:
    thread = threading.Thread(target=server.handle_request)
    thread.start()
    return thread


def _no_redirect_open(request: urllib.request.Request) -> urllib.error.HTTPError:
    opener = urllib.request.build_opener(_NoRedirect())
    with pytest.raises(urllib.error.HTTPError) as raised:
        opener.open(request, timeout=2)
    return raised.value


def _write_managed_config(tmp_path: Path) -> Path:
    template = BUILTIN_CATALOG.playlist("spain_spanish_news")
    playlist = activate_template(template, "playlist-id")
    path = tmp_path / MANAGED_STATE_FILENAME
    ManagedStateStore(path).save(ManagedState(playlists=(playlist,)))
    V11OperationalStore(tmp_path).initialize_from_legacy()
    return path


def _store(tmp_path: Path) -> SQLiteStore:
    store = SQLiteStore(tmp_path / "engine.sqlite3")
    store.initialize()
    return store


def _reloading_runner(tmp_path: Path, auth: _NeverAuth) -> ReloadingEngineCycleRunner:
    store = _store(tmp_path)
    diagnostic_store = DiagnosticEventStore(store.path)
    diagnostic_store.initialize()
    diagnostics = OperationalDiagnostics(diagnostic_store)
    detector_journal = PublicDetectorJournal(store)
    detector_journal.initialize()
    first_journal = SpotifyFirstJournal(store)
    first_journal.initialize()
    detector = PublicDetector(detector_journal, diagnostics)
    return ReloadingEngineCycleRunner(
        tmp_path,
        {},
        store,
        auth,  # type: ignore[arg-type]
        detector,
        detector_journal,
        first_journal,
    )


def test_runtime_interval_defaults_to_ten_minutes() -> None:
    assert _runtime_interval({}) == timedelta(minutes=10)
    assert _runtime_interval({"NEWS_PLAYLIST_INTERVAL_SECONDS": "600"}) == timedelta(minutes=10)


def test_runtime_interval_rejects_tight_retry_values() -> None:
    with pytest.raises(RuntimeError, match="at least 60 seconds"):
        _runtime_interval({"NEWS_PLAYLIST_INTERVAL_SECONDS": "59"})
    with pytest.raises(RuntimeError, match="must be an integer"):
        _runtime_interval({"NEWS_PLAYLIST_INTERVAL_SECONDS": "fast"})


def test_spotify_inactivity_defaults_to_24_hours_and_is_configurable() -> None:
    assert _spotify_inactivity({}) == timedelta(hours=24)
    assert _spotify_inactivity({"NEWS_PLAYLIST_SPOTIFY_INACTIVITY_HOURS": "12"}) == timedelta(
        hours=12
    )
    with pytest.raises(RuntimeError, match="must be at least 1"):
        _spotify_inactivity({"NEWS_PLAYLIST_SPOTIFY_INACTIVITY_HOURS": "0"})
    with pytest.raises(RuntimeError, match="must be an integer"):
        _spotify_inactivity({"NEWS_PLAYLIST_SPOTIFY_INACTIVITY_HOURS": "daily"})


def test_runtime_config_is_optional_until_managed_state_exists(tmp_path: Path) -> None:
    assert _load_runtime_config(tmp_path, {}) is None
    assert _load_runtime_config(tmp_path, {"NEWS_PLAYLIST_CONFIG": "  "}) is None


def test_runtime_config_loads_managed_state(tmp_path: Path) -> None:
    _write_managed_config(tmp_path)

    config = _load_runtime_config(tmp_path, {})

    assert config is not None
    assert [playlist.id for playlist in config.playlists] == [PlaylistId("spain_spanish_news")]


def test_obsolete_explicit_runtime_config_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="NEWS_PLAYLIST_CONFIG is no longer supported"):
        _load_runtime_config(
            tmp_path,
            {"NEWS_PLAYLIST_CONFIG": str(tmp_path / "missing.yaml")},
        )


def test_reloading_runner_revalidates_managed_config_each_cycle(tmp_path: Path) -> None:
    config_path = _write_managed_config(tmp_path)
    assert _load_runtime_config(tmp_path, {}) is not None

    auth = _NeverAuth()
    runner = _reloading_runner(tmp_path, auth)
    assert config_path.exists()
    (tmp_path / V11_OPERATIONAL_FILENAME).write_text(
        '{"schema_version":999,"playlists":[]}', encoding="utf-8"
    )

    result = runner.run_cycle()

    assert not result.ok
    assert "invalid managed configuration" in (result.error or "")
    assert auth.calls == 0


def test_reloading_runner_reports_effective_configuration_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_managed_config(tmp_path)
    config = _load_runtime_config(tmp_path, {})
    assert config is not None
    runner = _reloading_runner(tmp_path, _NeverAuth())

    class StubRunner:
        def __init__(self, *args, **kwargs):
            pass

        def run_cycle(self) -> EngineCycleResult:
            return EngineCycleResult(NOW, NOW, True, (), ())

    monkeypatch.setattr(engine_runtime, "EngineRunner", StubRunner)
    monkeypatch.setattr(engine_runtime, "_load_runtime_config", lambda *_args: config)

    assert runner.run_cycle().configuration_changed
    assert not runner.run_cycle().configuration_changed
    config = replace(
        config,
        playlists=(replace(config.playlists[0], retention_hours=72), *config.playlists[1:]),
    )
    assert runner.run_cycle().configuration_changed
    assert not runner.run_cycle().configuration_changed


def test_reloading_runner_fails_closed_if_managed_config_disappears(tmp_path: Path) -> None:
    _write_managed_config(tmp_path)
    assert _load_runtime_config(tmp_path, {}) is not None
    auth = _NeverAuth()
    runner = _reloading_runner(tmp_path, auth)
    (tmp_path / V11_OPERATIONAL_FILENAME).unlink()

    result = runner.run_cycle()

    assert not result.ok
    assert "invalid managed configuration" in (result.error or "")
    assert auth.calls == 0


def test_configured_engine_requires_production_spotify_auth(tmp_path: Path) -> None:
    _write_managed_config(tmp_path)

    with pytest.raises(RuntimeError, match="requires production Spotify"):
        serve(data_dir=tmp_path, stop_event=threading.Event(), environ={})


def test_unconfigured_runtime_stops_cleanly_when_requested(tmp_path: Path) -> None:
    stop = threading.Event()
    stop.set()

    assert serve(host="127.0.0.1", port=0, data_dir=tmp_path, stop_event=stop, environ={}) == 0


def test_serve_uses_default_or_explicit_handler_without_global_replacement(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    handlers: list[type[OperationalHealthHandler]] = []

    class _Server:
        timeout = 0.0

        def __init__(
            self,
            address: tuple[str, int],
            handler: type[OperationalHealthHandler],
        ) -> None:
            del address
            handlers.append(handler)

        def handle_request(self) -> None:
            raise AssertionError("pre-set stop event must avoid request handling")

        def server_close(self) -> None:
            return None

    class _InjectedHandler(OperationalHealthHandler):
        pass

    monkeypatch.setattr(engine_runtime, "HTTPServer", _Server)
    stop = threading.Event()
    stop.set()

    assert serve(data_dir=tmp_path / "default", stop_event=stop, environ={}) == 0
    assert engine_runtime.OperationalHealthHandler is OperationalHealthHandler
    assert (
        serve(
            data_dir=tmp_path / "injected",
            stop_event=stop,
            environ={},
            handler_type=_InjectedHandler,
        )
        == 0
    )

    assert handlers == [OperationalHealthHandler, _InjectedHandler]
    assert engine_runtime.OperationalHealthHandler is OperationalHealthHandler


def test_operational_status_page_reports_cycle_without_secret_material() -> None:
    status = OperationalStatus(configured=True)
    cycle = EngineCycleResult(
        started_at=NOW,
        finished_at=NOW + timedelta(seconds=12),
        ok=False,
        sources=(
            SourceCycleOutcome(
                source_id=SourceId("ser"),
                ok=False,
                episode_count=1,
                refreshed=False,
                refresh_reason="change",
                api_request_count=0,
                last_detector_success_at=NOW - timedelta(minutes=2),
                last_catalogue_refresh_at=NOW - timedelta(minutes=10),
                detector_ok=False,
                detector_changed=True,
                error="source unavailable",
            ),
        ),
        playlists=(
            PlaylistCycleOutcome(
                playlist_id=PlaylistId("spanish"),
                ok=True,
                desired_count=1,
                applied_count=1,
                wrote=False,
                last_success_at=NOW,
            ),
        ),
        error="cycle completed with 1 source failure(s) and 0 playlist failure(s)",
    )
    status.finish_cycle(cycle, next_run_at=NOW + timedelta(minutes=10))

    body = _operational_status_page(
        ready=True,
        spotify_state=AuthorizationState.CONNECTED,
        status=status,
    ).decode("utf-8")

    assert "Connected" in body
    assert "2026-08-30T10:10:00Z" in body
    assert "source unavailable" in body
    assert "<th>Detector</th>" in body
    assert "<th>Detector success</th>" in body
    assert "<th>Catalogue refresh</th>" in body
    assert "2026-08-30T09:58:00Z" in body
    assert "2026-08-30T09:50:00Z" in body
    assert 'href="/admin/diagnostics">Degraded · inspect diagnostics</a>' in body
    assert "1 cached / 0 API requests" in body
    assert "1 desired / 1 verified" in body
    assert "unchanged" in body
    for secret in (
        "access-token-sentinel",
        "refresh-token-sentinel",
        "authorization-code-sentinel",
        "pkce-verifier-sentinel",
    ):
        assert secret not in body


def test_blocked_source_status_does_not_claim_zero_desired_episodes() -> None:
    from news_bulletin_playlist.diagnostics_runtime import _safe_playlist_rows

    cycle = EngineCycleResult(
        started_at=NOW,
        finished_at=NOW,
        ok=False,
        sources=(),
        playlists=(
            PlaylistCycleOutcome(
                playlist_id=PlaylistId("spanish"),
                ok=False,
                desired_count=0,  # Skipped evaluation, not an empty authoritative catalogue.
                applied_count=None,
                wrote=None,
                last_success_at=NOW - timedelta(hours=4),
                block_reason="coverage_unproven_null_slot",
                blocked_source_ids=(SourceId("rne"),),
                write_outcome="not_attempted",
            ),
        ),
    )
    for html_body in (engine_runtime._playlist_rows(cycle), _safe_playlist_rows(cycle)):
        assert "not evaluated / unverified" in html_body
        assert "preserved" in html_body.lower()
        assert "rne" in html_body
        assert "0 desired" not in html_body
        assert "2026-08-30T06:00:00Z" in html_body
    assert "coverage_unproven_null_slot" in engine_runtime._playlist_rows(cycle)


def test_operational_callback_and_status_never_expose_oauth_sentinels(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    transport = _SentinelTokenTransport()
    service = SpotifyAuthService(
        client_id="client-id",
        redirect_uri="https://news.example.test/admin/spotify/callback",
        store=SpotifyCredentialStore(tmp_path / "spotify-auth.json"),
        transport=transport,
    )
    status = OperationalStatus(configured=True)
    previous = (
        OperationalHealthHandler.data_dir,
        OperationalHealthHandler.admin_security,
        OperationalHealthHandler.spotify_auth,
        OperationalHealthHandler.operational_status,
        OperationalHealthHandler.engine_lifecycle,
    )
    lifecycle = _WakeTrackingLifecycle()
    security = AdminSecurity("long-enough-admin-password")
    OperationalHealthHandler.data_dir = tmp_path
    OperationalHealthHandler.admin_security = security
    OperationalHealthHandler.spotify_auth = service
    OperationalHealthHandler.operational_status = status
    OperationalHealthHandler.engine_lifecycle = lifecycle  # type: ignore[assignment]
    server = HTTPServer(("127.0.0.1", 0), OperationalHealthHandler)
    base_url = f"http://127.0.0.1:{server.server_port}"
    session_id = admin_session_manager_for(security).create_session()
    cookie = f"{ADMIN_SESSION_COOKIE}={session_id}"

    authorize_url = service.start_authorization()
    state = urllib.parse.parse_qs(urllib.parse.urlsplit(authorize_url).query)["state"][0]
    code = "authorization-code-sentinel"
    callback_url = f"{base_url}/admin/spotify/callback?" + urllib.parse.urlencode(
        {"state": state, "code": code}
    )

    try:
        thread = _serve_one(server)
        try:
            successful_callback = _no_redirect_open(
                urllib.request.Request(callback_url, headers={"Cookie": cookie})
            )
            successful_body = successful_callback.read().decode("utf-8")
            successful_headers = str(successful_callback.headers)
        finally:
            thread.join(timeout=2)
        assert successful_callback.code == HTTPStatus.SEE_OTHER

        thread = _serve_one(server)
        try:
            with pytest.raises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(
                    urllib.request.Request(callback_url, headers={"Cookie": cookie}),
                    timeout=2,
                )
            replay_body = raised.value.read().decode("utf-8")
        finally:
            thread.join(timeout=2)
        assert raised.value.code == HTTPStatus.BAD_REQUEST

        thread = _serve_one(server)
        try:
            with urllib.request.urlopen(f"{base_url}/", timeout=2) as response:
                status_body = response.read().decode("utf-8")
        finally:
            thread.join(timeout=2)

        assert len(transport.exchange_calls) == 1
        assert lifecycle.wake_calls == 1
        verifier = transport.exchange_calls[0]["verifier"]
        captured = capsys.readouterr()
        surfaces = (
            successful_body,
            successful_headers,
            replay_body,
            status_body,
            captured.out,
            captured.err,
        )
        for secret in (
            code,
            verifier,
            "access-token-sentinel",
            "refresh-token-sentinel",
        ):
            assert all(secret not in surface for surface in surfaces)
    finally:
        server.server_close()
        (
            OperationalHealthHandler.data_dir,
            OperationalHealthHandler.admin_security,
            OperationalHealthHandler.spotify_auth,
            OperationalHealthHandler.operational_status,
            OperationalHealthHandler.engine_lifecycle,
        ) = previous


def test_auth_synchronization_serializes_competing_operations() -> None:
    synchronization = AuthSynchronization()
    first_entered = threading.Event()
    release_first = threading.Event()
    second_entered = threading.Event()

    def first() -> None:
        with synchronization.hold():
            first_entered.set()
            assert release_first.wait(timeout=2)

    def second() -> None:
        assert first_entered.wait(timeout=2)
        with synchronization.hold():
            second_entered.set()

    first_thread = threading.Thread(target=first)
    second_thread = threading.Thread(target=second)
    first_thread.start()
    second_thread.start()
    assert first_entered.wait(timeout=2)
    assert not second_entered.wait(timeout=0.05)
    release_first.set()
    assert second_entered.wait(timeout=2)
    first_thread.join(timeout=2)
    second_thread.join(timeout=2)
    assert not first_thread.is_alive()
    assert not second_thread.is_alive()
