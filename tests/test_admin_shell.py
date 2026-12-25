from __future__ import annotations

import logging
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest
from _html import assert_valid_admin_html
from _http_handler import HandlerCaptureMixin, captured_response, initialize_handler_capture

from news_bulletin_playlist.admin_credential import AdminCredential, AdminCredentialStore
from news_bulletin_playlist.catalog import BUILTIN_CATALOG
from news_bulletin_playlist.diagnostics import DiagnosticEventStore, DiagnosticSeverity
from news_bulletin_playlist.diagnostics_live import LIVE_SCRIPT_PATH
from news_bulletin_playlist.diagnostics_runtime import DiagnosticOperationalHealthHandler
from news_bulletin_playlist.engine import (
    EngineCycleResult,
    OperationalStatus,
    PlaylistCycleOutcome,
    SourceCycleOutcome,
)
from news_bulletin_playlist.engine_runtime import (
    ConfigurationSynchronization,
    EngineLifecycleController,
    _load_scheduler_interval,
)
from news_bulletin_playlist.lan_admin import LanAdminSecurity, build_engine_runtime_auth
from news_bulletin_playlist.managed_admin import ManagedAdminService
from news_bulletin_playlist.managed_admin_web import render_managed_admin_page
from news_bulletin_playlist.managed_state import ManagedStateStore
from news_bulletin_playlist.models import OrderingPolicy, SourceId
from news_bulletin_playlist.persistence import PersistenceError, PlaylistOverflow
from news_bulletin_playlist.runtime_diagnostics import OperationalDiagnostics
from news_bulletin_playlist.scheduler_interval import INTERVAL_FILENAME
from news_bulletin_playlist.spotify.auth import AuthorizationState
from news_bulletin_playlist.v11_managed_adapter import open_managed_state_store
from news_bulletin_playlist.web_ui import web_preferences

_PASSWORD = "long-enough-admin-password"
_SECRET = "raw-provider-error-sentinel"
_NOW = datetime(2026, 9, 23, 10, 0, tzinfo=UTC)


class _SpotifyState:
    def authorization_state(self) -> AuthorizationState:
        return AuthorizationState.CONNECTED


class _FakeSpotifyClient:
    def create_playlist(
        self,
        name: str,
        *,
        public: bool = True,
        description: str = "",
    ) -> dict[str, Any]:
        del name, description
        assert public is True
        return {"id": "admin-shell-destination"}


class _Factory:
    def __call__(self, access_token: str) -> _FakeSpotifyClient:
        del access_token
        return _FakeSpotifyClient()


class _Handler(HandlerCaptureMixin, DiagnosticOperationalHealthHandler):
    def __init__(
        self,
        *,
        tmp_path: Path,
        path: str,
        service: ManagedAdminService | None,
        password: str | None = _PASSWORD,
        status: OperationalStatus | None = None,
    ) -> None:
        self.data_dir = tmp_path
        self.admin_security = LanAdminSecurity(_PASSWORD)
        self.spotify_auth = _SpotifyState()  # type: ignore[assignment]
        self.operational_status = status or OperationalStatus(configured=False)
        self.engine_lifecycle = None
        self.auth_synchronization = None
        self.configuration_synchronization = ConfigurationSynchronization()
        self.managed_admin_service = service
        self.managed_admin_auth = None
        store = DiagnosticEventStore(tmp_path / "diagnostics.sqlite3")
        store.initialize()
        self.diagnostic_store = store
        self.spotify_request_metrics = None
        self.operational_diagnostics = None
        initialize_handler_capture(self, path=path, password=password)


def _service(tmp_path: Path) -> ManagedAdminService:
    return ManagedAdminService(
        ManagedStateStore(tmp_path / "managed-state.json"),
        client_factory=_Factory(),
    )


def _get(
    tmp_path: Path,
    *,
    path: str,
    service: ManagedAdminService | None,
    password: str | None = _PASSWORD,
    status: OperationalStatus | None = None,
) -> tuple[HTTPStatus, str]:
    handler = _Handler(
        tmp_path=tmp_path,
        path=path,
        service=service,
        password=password,
        status=status,
    )
    handler.do_GET()
    response = captured_response(handler)
    return HTTPStatus(response.status), response.payload.decode("utf-8")


def test_admin_routes_require_auth_and_share_navigation(tmp_path: Path) -> None:
    service = _service(tmp_path)
    paths = ("/admin/", "/admin/sources", "/admin/diagnostics")

    for path in paths:
        status, _body = _get(tmp_path, path=path, service=service, password=None)
        assert status is HTTPStatus.SEE_OTHER

    pages = {path: _get(tmp_path, path=path, service=service)[1] for path in paths}
    expected_active = {
        "/admin/": "/admin/",
        "/admin/sources": "/admin/sources",
        "/admin/diagnostics": "/admin/diagnostics",
    }
    for path, body in pages.items():
        allowed = (LIVE_SCRIPT_PATH,) if path == "/admin/diagnostics" else ()
        assert_valid_admin_html(body, allowed_external_scripts=allowed)
        assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in body
        assert '<a class="admin-tab" href="/admin/">Playlists</a>' in body or (path == "/admin/")
        assert 'href="/admin/sources"' in body
        assert 'href="/admin/diagnostics"' in body
        assert "Copyright (c) 2026 Roberto Ribes" in body
        assert '<a class="button" href="/">Status</a>' in body
        assert 'action="/admin/logout"' in body
        assert body.count('aria-current="page"') == 1
        active = expected_active[path]
        assert f'class="admin-tab is-active" href="{active}" aria-current="page"' in body


def test_playlists_keep_source_controls_and_sources_move_to_read_only_page(
    tmp_path: Path,
) -> None:
    service = _service(tmp_path)
    playlists_status, playlists = _get(tmp_path, path="/admin/", service=service)
    sources_status, sources = _get(tmp_path, path="/admin/sources", service=service)

    assert playlists_status is HTTPStatus.OK
    assert sources_status is HTTPStatus.OK
    assert 'id="source-catalog-heading"' not in playlists
    assert 'name="source_id"' in playlists
    control_ids = re.findall(
        r'<input id="([^"]+)" type="checkbox" name="source_id"',
        playlists,
    )
    assert control_ids
    assert len(control_ids) == len(set(control_ids))

    assert 'id="source-catalog-heading"' in sources
    assert '<div class="card table-card"><div class="table-scroll">' in sources
    assert '<th scope="col">Origin</th>' in sources
    assert '<th scope="col">Ownership</th>' in sources
    assert "Built-in" in sources
    for source_name in (
        "Cadena SER",
        "Radio Nacional de España",
        "Onda Cero",
        "ABC — Las Noticias de ABC",
        "CNN 5 Cosas",
    ):
        assert source_name in sources
    assert 'action="/admin/logout"' in sources
    assert 'type="checkbox" name="source_id"' not in sources
    assert 'action="/admin/sources/audit"' in sources
    assert 'href="/admin/sources/new">Add source</a>' in sources
    assert "Remove source" not in sources


def test_un_origin_is_rendered_in_sources_and_playlist_selectors(tmp_path: Path) -> None:
    service = _service(tmp_path)
    _, sources = _get(tmp_path, path="/admin/sources", service=service)
    _, playlists = _get(tmp_path, path="/admin/", service=service)

    assert re.search(
        r"United Nations — UN News Today.*?</td><td>UN</td><td><code>INT</code></td><td>en",
        sources,
    )
    assert re.search(
        r"United Nations — ONU en minutos.*?</td><td>UN</td><td><code>INT</code></td><td>es",
        sources,
    )
    assert "United Nations — UN News Today (UN · INT · en)" in playlists
    assert "United Nations — ONU en minutos (UN · INT · es)" in playlists
    assert "United Nations — UN News Today (US ·" not in playlists
    assert "United Nations — ONU en minutos (US ·" not in playlists


def test_sources_are_readable_without_oauth_after_authentication(tmp_path: Path) -> None:
    open_managed_state_store(tmp_path)
    unauthorized, _ = _get(
        tmp_path,
        path="/admin/sources",
        service=None,
        password=None,
    )
    authenticated, body = _get(
        tmp_path,
        path="/admin/sources",
        service=None,
    )

    assert unauthorized is HTTPStatus.SEE_OTHER
    assert authenticated is HTTPStatus.OK
    assert "Broadcasters and sources" in body
    assert "Available source examples" in body
    assert "Import sources" in body
    assert 'action="/admin/sources/audit"' not in body


def test_diagnostics_shell_preserves_filters_metrics_and_mobile_table_wrapper(
    tmp_path: Path,
) -> None:
    status, body = _get(
        tmp_path,
        path="/admin/diagnostics?severity=warning&source=rne&hours=168&limit=50",
        service=_service(tmp_path),
    )

    assert status is HTTPStatus.OK
    assert 'action="/admin/diagnostics"' in body
    assert '<option value="WARNING" selected>WARNING</option>' in body
    assert 'name="source" value="rne"' in body
    assert '<option value="168" selected>7 days</option>' in body
    assert 'name="limit" min="1" max="500"' in body
    assert "/admin/diagnostics/export.zip?" in body
    assert 'id="spotify-request-metrics-heading"' in body
    assert "Spotify request metrics are unavailable." in body
    assert '<div class="card table-card"><div class="table-scroll">' in body
    assert '<th scope="col">Details</th>' in body


def test_admin_shell_escapes_operator_messages(tmp_path: Path) -> None:
    service = _service(tmp_path)
    sentinel = '<script>alert("admin")</script> & "quoted"'
    body = render_managed_admin_page(
        snapshot=service.snapshot(),
        state=service.store.load(),
        catalog=BUILTIN_CATALOG,
        spotify_state=AuthorizationState.CONNECTED,
        csrf_token='csrf-<&"token',
        last_cycle=None,
        lan_mode=False,
        notice=sentinel,
        error=sentinel,
    ).decode()

    assert_valid_admin_html(body)
    assert sentinel not in body
    assert "&lt;script&gt;alert(&quot;" in body
    assert 'value="csrf-&lt;&amp;&quot;token"' in body


def test_admin_html_never_echoes_raw_cycle_errors(tmp_path: Path) -> None:
    service = _service(tmp_path)
    template = BUILTIN_CATALOG.playlist("spain_spanish_news")
    managed = service.activate(
        template_id=template.id,
        display_name=template.display_name,
        description=template.description,
        cover_id=template.cover_id,
        source_ids=template.default_source_ids,
        access_token="setup-token",
    )
    cycle = EngineCycleResult(
        started_at=_NOW,
        finished_at=_NOW + timedelta(seconds=1),
        ok=False,
        sources=(
            SourceCycleOutcome(
                source_id=SourceId("rne"),
                ok=False,
                episode_count=0,
                refreshed=False,
                refresh_reason="change",
                api_request_count=0,
                detector_ok=False,
                detector_changed=True,
                last_detector_success_at=None,
                last_catalogue_refresh_at=None,
                error=_SECRET,
            ),
        ),
        playlists=(
            PlaylistCycleOutcome(
                playlist_id=managed.id,
                ok=False,
                desired_count=0,
                applied_count=None,
                wrote=None,
                last_success_at=None,
                error=_SECRET,
            ),
        ),
        error=_SECRET,
    )
    operational = OperationalStatus(configured=True)
    operational.finish_cycle(cycle, next_run_at=_NOW + timedelta(minutes=10))

    _, playlists = _get(
        tmp_path,
        path="/admin/",
        service=service,
        status=operational,
    )
    _, sources = _get(
        tmp_path,
        path="/admin/sources",
        service=service,
        status=operational,
    )

    assert _SECRET not in playlists
    assert _SECRET not in sources
    assert "Failed — see Diagnostics" in playlists
    assert ">Failed<" in sources
    assert_valid_admin_html(playlists)
    assert "<summary>Edit playlist settings</summary>" in playlists
    assert "<summary>Spotify management</summary>" in playlists
    assert 'action="/admin/playlists/update"' in playlists
    assert 'action="/admin/playlists/sync"' in playlists
    assert 'action="/admin/playlists/stop"' in playlists
    assert f"{len(managed.source_ids)} assigned sources" in playlists
    assert "Playback order: Newest edition first" in playlists
    assert "Last cycle: applied unknown · desired 0" in playlists
    assert "<summary>Export playlists and configuration</summary>" in playlists
    assert 'href="/admin/playlists/export-all.zip"' in playlists
    assert 'href="/admin/playlists/export-configuration.zip"' in playlists


def test_playlist_summary_shows_opt_in_order_and_last_cycle_counts(tmp_path: Path) -> None:
    service = _service(tmp_path)
    template = BUILTIN_CATALOG.playlist("spain_spanish_news")
    managed = service.activate(
        template_id=template.id,
        display_name=template.display_name,
        description=template.description,
        cover_id=template.cover_id,
        source_ids=template.default_source_ids,
        access_token="setup-token",
    )
    ordered = replace(managed, ordering_override=OrderingPolicy.LATEST_PER_SOURCE_FIRST)
    snapshot = replace(service.snapshot(), managed=(ordered,))
    state = replace(service.store.load(), schema_version=11, playlists=(ordered,))
    cycle = EngineCycleResult(
        started_at=_NOW,
        finished_at=_NOW + timedelta(seconds=1),
        ok=True,
        sources=(),
        playlists=(
            PlaylistCycleOutcome(
                playlist_id=managed.id,
                ok=True,
                desired_count=17,
                applied_count=17,
                wrote=False,
                last_success_at=_NOW,
            ),
        ),
    )
    body = render_managed_admin_page(
        snapshot=snapshot,
        state=state,
        catalog=BUILTIN_CATALOG,
        spotify_state=AuthorizationState.CONNECTED,
        csrf_token="csrf",
        last_cycle=cycle,
        lan_mode=False,
    ).decode()
    assert_valid_admin_html(body)
    assert "Playback order: Latest eligible bulletin per source first" in body
    assert "Last cycle: applied 17 · desired 17" in body
    assert "<summary>Edit playlist settings</summary>" in body
    assert 'action="/admin/playlists/ordering"' in body

    with web_preferences("news_playlist_language=es"):
        body = render_managed_admin_page(
            snapshot=snapshot,
            state=state,
            catalog=BUILTIN_CATALOG,
            spotify_state=AuthorizationState.CONNECTED,
            csrf_token="csrf",
            last_cycle=cycle,
            lan_mode=False,
        ).decode()
    assert_valid_admin_html(body)
    assert "Orden de reproducción: Último boletín válido de cada emisora primero" in body
    assert "Último ciclo: aplicados 17 · deseados 17" in body
    assert '<summary lang="es">Editar configuración de la lista</summary>' in body
    assert "Guardar lista" in body
    assert "Guardar orden de reproducción" in body
    assert "Desactiva la reproducción aleatoria y la ordenación personalizada" in body
    assert "Los episodios fuera de este intervalo inclusivo" in body
    assert "Dejar de gestionar (conservar la lista en Spotify)" in body
    assert 'name="min_duration_minutes"' in body
    assert 'name="max_duration_minutes"' in body
    assert 'name="source_id"' in body
    for action in ("update", "ordering", "sync", "stop"):
        assert f'action="/admin/playlists/{action}"' in body
    assert 'name="csrf_token" value="csrf"' in body
    assert 'href="https://open.spotify.com/playlist/admin-shell-destination"' in body


def test_playlist_portability_controls_expose_only_v3() -> None:
    from news_bulletin_playlist.playlist_import_web import upload_page
    from news_bulletin_playlist.portable_playlists_web import portable_controls

    controls = portable_controls("managed", "test", "portable")
    assert "Export complete ZIP v3" in controls
    assert "version=2" not in controls and "version=3" in controls
    assert controls.count("/admin/playlists/export.zip?") == 1
    for held in (False, True):
        body = upload_page("csrf", inspection_hold=held).decode()
        assert_valid_admin_html(body)
        assert 'action="/admin/playlists/import/v3/preview"' in body
        assert 'action="/admin/playlists/import/v2/preview"' not in body
        assert 'action="/admin/playlists/import/preview"' not in body
        assert body.count("required disabled") == (1 if held else 0)

    with web_preferences("news_playlist_language=es"):
        controls = portable_controls("managed", "test", "portable")
        assert "Exportar ZIP v3 completo" in controls
        assert "version=3" in controls and "version=2" not in controls
        assert "Preparar identidad para exportación portable" in portable_controls(
            "draft", "test", None
        )
        for held in (False, True):
            body = upload_page("csrf", inspection_hold=held).decode()
            assert_valid_admin_html(body)
            assert "Importar ZIP v3 completo de lista" in body
            assert "la vista previa es de solo lectura" in body
            assert "Vista previa de ZIP v3" in body
            assert 'action="/admin/playlists/import/v3/preview"' in body
            assert 'name="csrf_token" value="csrf"' in body
            assert body.count("required disabled") == (1 if held else 0)
            assert ("las escrituras en Spotify están bloqueadas" in body) == held


def test_theme_selection_is_browser_only_even_during_hold(tmp_path: Path) -> None:
    handler = _Handler(
        tmp_path=tmp_path,
        path="/appearance?theme=green&view=diagnostics",
        service=None,
        password=None,
    )
    handler.inspection_hold = True
    before = sorted(path.name for path in tmp_path.iterdir())
    handler.do_GET()
    response = captured_response(handler)
    assert response.status is HTTPStatus.SEE_OTHER
    assert response.extra_headers == {
        "Location": "/admin/diagnostics",
        "Set-Cookie": "news_playlist_theme=green; Path=/; Max-Age=31536000; HttpOnly; SameSite=Lax",
    }
    assert sorted(path.name for path in tmp_path.iterdir()) == before

    for query in (
        "theme=unknown&view=status",
        "theme=green&view=https://example.com",
        "theme=green&view=//example.com",
        "theme=green&theme=dark&view=status",
        "theme=green&view=status&other=x",
        "theme=green",
    ):
        handler.path = f"/appearance?{query}"
        handler.do_GET()
        response = captured_response(handler)
        assert response.status is HTTPStatus.BAD_REQUEST
        assert response.extra_headers == {}

    handler.path = "/admin/diagnostics"
    handler.do_GET()
    assert captured_response(handler).status is HTTPStatus.SEE_OTHER


def test_theme_cookie_applies_to_admin_and_login_without_leaking(tmp_path: Path) -> None:
    service = _service(tmp_path)
    for path in ("/admin/", "/admin/sources", "/admin/diagnostics"):
        handler = _Handler(tmp_path=tmp_path, path=path, service=service)
        cookie = handler.headers["Cookie"]
        handler.headers.replace_header("Cookie", f"{cookie}; news_playlist_theme=green")
        handler.do_GET()
        body = captured_response(handler).payload.decode()
        assert "Theme: Dark green" in body
        assert "--accent: #1ed760;" in body
        allowed = (LIVE_SCRIPT_PATH,) if path == "/admin/diagnostics" else ()
        assert_valid_admin_html(body, allowed_external_scripts=allowed)

    login = _Handler(tmp_path=tmp_path, path="/admin/login", service=None, password=None)
    login.headers["Cookie"] = "news_playlist_theme=light"
    login.do_GET()
    body = captured_response(login).payload.decode()
    assert "Theme: Light" in body
    assert "color-scheme: light;" in body

    _, body = _get(tmp_path, path="/admin/", service=service)
    assert "Theme: System" in body
    assert "prefers-color-scheme: light" in body


def test_language_selection_is_independent_and_preserves_hold(tmp_path: Path) -> None:
    handler = _Handler(
        tmp_path=tmp_path,
        path="/appearance?language=es&view=status",
        service=None,
        password=None,
    )
    handler.inspection_hold = True
    handler.headers["Cookie"] = "news_playlist_theme=green"
    before = sorted(path.name for path in tmp_path.iterdir())
    handler.do_GET()
    response = captured_response(handler)
    assert response.status is HTTPStatus.SEE_OTHER
    assert response.extra_headers["Location"] == "/"
    assert response.extra_headers["Set-Cookie"] == (
        "news_playlist_language=es; Path=/; Max-Age=31536000; HttpOnly; SameSite=Lax"
    )
    assert sorted(path.name for path in tmp_path.iterdir()) == before

    for query in (
        "language=fr&view=status",
        "language=es&view=//example.com",
        "language=es&language=en&view=status",
        "language=es&theme=green&view=status",
    ):
        handler.path = f"/appearance?{query}"
        handler.do_GET()
        response = captured_response(handler)
        assert response.status is HTTPStatus.BAD_REQUEST
        assert response.extra_headers == {}


def test_spanish_login_and_admin_navigation(tmp_path: Path) -> None:
    service = _service(tmp_path)
    for path in ("/admin/", "/admin/sources", "/admin/diagnostics"):
        handler = _Handler(tmp_path=tmp_path, path=path, service=service)
        cookie = handler.headers["Cookie"]
        handler.headers.replace_header("Cookie", f"{cookie}; news_playlist_language=es")
        handler.do_GET()
        body = captured_response(handler).payload.decode()
        assert '<html lang="es">' in body
        assert "Cerrar sesión" in body
        assert "Listas de reproducción" in body
        assert "Emisoras" in body
        assert "Diagnósticos" in body
        assert "siguen en inglés" in body
        assert '<div lang="en">' in body
        if path != "/admin/diagnostics":
            assert '<div class="warning" lang="es">' in body
            assert "nunca lo expongas a Internet." in body
        expected_intro = {
            "/admin/": "Gestiona qué listas se publican",
            "/admin/sources": "Consulta las emisoras y fuentes de noticias",
            "/admin/diagnostics": "Consulta los eventos operativos sin datos sensibles",
        }
        assert f'<p class="page-intro">{expected_intro[path]}' in body
        if path == "/admin/":
            assert "Volver a conectar Spotify" in body
            assert 'id="active-playlists-heading" lang="es">Listas activas' in body
            assert "Autorización de Spotify: Conectado" in body
            assert "Todavía no hay listas gestionadas." in body
            assert "Todavía no hay borradores de listas personalizadas." in body
            assert "Cada lista conserva su propia selección de emisoras" in body
            assert "Publicar un borrador es una acción independiente." in body
            assert "Ver ejemplos opcionales (" in body
            assert "Ver plantillas disponibles (" in body
            assert "Crea una lista en Spotify y sube la portada incluida" in body
        if path == "/admin/sources":
            assert "Radiodifusoras y emisoras" in body
            assert '<th scope="col" lang="es">Origen</th>' in body
            assert '<th scope="col" lang="es">Acciones</th>' in body
            assert "Exportar emisora" in body
            assert "Sin datos del ciclo" in body
            assert "Añadir emisora" in body
            assert "Exportar todas las emisoras" in body
            assert "Exportar todas las auditorías" in body
            assert 'action="/admin/sources/audits/export"' in body
            assert 'href="/admin/sources/import"' in body
        if path == "/admin/diagnostics":
            assert "Eventos estructurados" in body
            assert "Aplicar filtros" in body
            assert "Las métricas de peticiones a Spotify no están disponibles." in body
            assert 'name="severity"' in body
            assert 'value="WARNING">WARNING</option>' in body
            assert 'href="/admin/diagnostics/export.zip?' in body
        allowed = (LIVE_SCRIPT_PATH,) if path == "/admin/diagnostics" else ()
        assert_valid_admin_html(body, allowed_external_scripts=allowed)

    login = _Handler(tmp_path=tmp_path, path="/admin/login", service=None, password=None)
    login.headers["Cookie"] = "news_playlist_language=es; news_playlist_theme=green"
    login.do_GET()
    body = captured_response(login).payload.decode()
    assert '<html lang="es">' in body
    assert "Iniciar sesión" in body
    assert "Contraseña" in body
    assert "Modo de red local de confianza." in body
    assert "Tema: Oscuro verde" in body
    assert 'name="password"' in body
    _, body = _get(tmp_path, path="/admin/", service=service)
    assert '<html lang="en">' in body


def test_spanish_admin_hold_preserves_safety_warning(tmp_path: Path) -> None:
    service = _service(tmp_path)
    service.create_local_template(
        display_name="Noticias disabled",
        description="Curated headlines",
        cover_id="international_english_news",
        source_ids=(SourceId("cnn"),),
        retention_hours=48,
        max_episodes=25,
        min_duration_minutes=0,
        max_duration_minutes=30,
    )
    with web_preferences("news_playlist_language=es"):
        body = render_managed_admin_page(
            snapshot=service.snapshot(),
            state=service.store.load(),
            catalog=BUILTIN_CATALOG,
            spotify_state=AuthorizationState.CONNECTED,
            csrf_token="csrf",
            last_cycle=None,
            lan_mode=True,
            inspection_hold=True,
        ).decode()
    assert_valid_admin_html(body)
    assert 'role="alert" lang="es"' in body
    assert "las escrituras en Spotify están suspendidas" in body
    assert "El planificador está detenido" in body
    assert "SHA-256 exacto" in body
    assert "ninguna escritura en Spotify." in body
    assert 'action="/admin/spotify/connect"' in body
    assert 'name="csrf_token" value="csrf"' in body
    assert '<button class="button" type="submit" lang="es" disabled>' in body
    assert re.search(
        r'<input type="text" name="display_name"[^>]*value="Noticias disabled" disabled>',
        body,
    )
    assert "<fieldset disabled>" not in body
    assert 'href="/admin/playlists/export-configuration.zip"' in body


def test_spanish_draft_controls_keep_local_and_spotify_actions_separate(tmp_path: Path) -> None:
    service = _service(tmp_path)
    draft = service.create_local_template(
        display_name="My international briefs",
        description="Curated headlines",
        cover_id="international_english_news",
        source_ids=(SourceId("cnn"),),
        retention_hours=48,
        max_episodes=25,
        min_duration_minutes=0,
        max_duration_minutes=30,
    )
    before = service.store.load()
    with web_preferences("news_playlist_language=es"):
        body = render_managed_admin_page(
            snapshot=service.snapshot(),
            state=before,
            catalog=BUILTIN_CATALOG,
            spotify_state=AuthorizationState.CONNECTED,
            csrf_token="csrf",
            last_cycle=None,
            lan_mode=False,
        ).decode()
    assert_valid_admin_html(body)
    assert "Crear borrador de lista" in body
    assert "Guardar borrador local" in body
    assert "Exportar todo en ZIP v3" in body
    assert "Exportar configuración" in body
    assert "Excluye los vínculos a destinos de Spotify" in body
    assert "no una copia de seguridad completa de la instalación" in body
    assert "Subir y seleccionar portada personalizada" in body
    assert "Guarda la imagen personalizada localmente; no contacta con Spotify." in body
    assert "Atribución a News Bulletin Playlist activada" in body
    assert "Guardar este formulario no actualiza Spotify" in body
    assert 'action="/admin/owner-covers/upload"' in body
    assert 'name="image" accept="image/jpeg,image/png" required' in body
    assert "Curated headlines" in body
    assert "Guardar cambios del borrador" in body
    assert "Eliminar borrador local" in body
    assert "Crear lista en Spotify a partir del borrador" in body
    assert "Solo borrador local. No se crea, modifica ni elimina ningún destino de Spotify." in body
    assert "My international briefs" in body
    assert f'name="template_id" value="{draft.id}"' in body
    for action in ("templates/create", "templates/update", "templates/delete", "activate"):
        assert f'action="/admin/playlists/{action}"' in body
    assert 'name="csrf_token" value="csrf"' in body
    assert service.store.load() == before


def test_credential_forms_disclose_inspection_hold_and_block_writes(tmp_path: Path) -> None:
    env = {"NEWS_PLAYLIST_ADMIN_MODE": "lan", "SPOTIFY_CLIENT_ID": "client-id"}
    store = AdminCredentialStore(tmp_path)
    for path, settings in (
        ("/admin/credentials/setup", {**env, "NEWS_PLAYLIST_ADMIN_PASSWORD": _PASSWORD}),
        ("/admin/credentials/change", env),
    ):
        if path.endswith("/change"):
            store.initialize(AdminCredential.create("admin", _PASSWORD))
        security, _ = build_engine_runtime_auth(tmp_path, environ=settings)
        assert isinstance(security, LanAdminSecurity)
        handler = _Handler(tmp_path=tmp_path, path=path, service=None, password=None)
        handler.admin_security = security
        initialize_handler_capture(handler, path=path, password=_PASSWORD)
        handler.inspection_hold = True
        handler.do_GET()
        response = captured_response(handler)
        assert response.status == HTTPStatus.OK
        body = response.payload.decode()
        assert "NOT production ready" in body
        assert "<fieldset disabled>" in body
        assert 'name="csrf_token" value=""' in body
        assert _PASSWORD not in body
        before = store.load()
        handler.do_POST()
        assert captured_response(handler).status == HTTPStatus.LOCKED
        assert store.load() == before

        handler.inspection_hold = False
        handler.do_GET()
        body = captured_response(handler).payload.decode()
        assert "<fieldset disabled>" not in body
        assert "NOT production ready" not in body
        assert 'name="csrf_token" value=""' not in body


def test_held_login_stays_available_but_discloses_inspection(tmp_path: Path) -> None:
    handler = _Handler(tmp_path=tmp_path, path="/admin/login", service=None, password=None)
    handler.inspection_hold = True
    handler.headers["Cookie"] = "news_playlist_language=es"
    handler.do_GET()
    body = captured_response(handler).payload.decode()
    assert "Todas las escrituras de" in body
    assert 'action="/admin/login"' in body
    assert "<fieldset disabled>" not in body


def _clear_confirmation_token(body: str) -> str:
    token = re.search(
        r'action="/admin/diagnostics/clear">\s*<input type="hidden" name="csrf_token" '
        r'value="([^"]+)"',
        body,
    )
    assert token is not None
    return token[1]


def test_clear_diagnostics_confirmation_and_one_use_csrf(tmp_path: Path) -> None:
    path = "/admin/diagnostics/clear"
    handler = _Handler(tmp_path=tmp_path, path=path, service=None)
    store = handler.diagnostic_store
    store.record(
        occurred_at=_NOW,
        severity=DiagnosticSeverity.INFO,
        component="engine",
        event_name="cycle_completed",
    )
    handler.do_GET()
    response = captured_response(handler)
    assert response.status == HTTPStatus.OK
    body = response.payload.decode()
    assert_valid_admin_html(body)
    assert "<script" not in body
    assert "regardless of current filters" in body
    assert len(store.list_events()) == 1
    token = _clear_confirmation_token(body)
    logout = re.search(
        r'action="/admin/logout"><input type="hidden" name="csrf_token" value="([^"]+)"',
        body,
    )
    assert logout is not None
    assert logout[1] != token
    handler._form = {"csrf_token": [logout[1]], "confirm": ["clear"]}
    handler.do_POST()
    assert captured_response(handler).status == HTTPStatus.FORBIDDEN
    assert len(store.list_events()) == 1
    handler._form = {"csrf_token": ["wrong"], "confirm": ["clear"]}
    handler.do_POST()
    assert captured_response(handler).status == HTTPStatus.FORBIDDEN
    assert len(store.list_events()) == 1

    for invalid in ({}, {"confirm": ["cancel"]}, {"confirm": ["clear", "clear"]}):
        handler._form = {"csrf_token": [token], **invalid}
        handler.do_POST()
        assert captured_response(handler).status == HTTPStatus.BAD_REQUEST
        assert len(store.list_events()) == 1

    handler._form = {"csrf_token": [token], "confirm": ["clear"]}
    handler.inspection_hold = True
    handler.do_POST()
    assert captured_response(handler).status == HTTPStatus.LOCKED
    assert len(store.list_events()) == 1
    handler.inspection_hold = False
    handler.do_POST()
    response = captured_response(handler)
    assert response.status == HTTPStatus.SEE_OTHER
    assert response.extra_headers["Location"] == "/admin/diagnostics?notice=cleared"
    events = store.list_events()
    assert len(events) == 1
    assert events[0].event_name == "diagnostic_history_cleared"
    assert events[0].details == {"outcome": "applied", "removed_count": 1}

    handler.do_POST()
    assert captured_response(handler).status == HTTPStatus.FORBIDDEN
    assert store.list_events() == events

    handler.path = "/admin/diagnostics?notice=cleared"
    handler.do_GET()
    body = captured_response(handler).payload.decode()
    assert "Diagnostic history cleared." in body
    assert "Retention: 30 days · max 100,000 events" in body
    assert 'href="/admin/diagnostics/clear"' in body
    assert 'href="/admin/diagnostics/export.zip?' in body
    live_url = re.search(r'data-url="([^"]+)"', body)
    assert live_url is not None
    assert "notice=cleared" not in live_url[1]


def test_clear_diagnostics_requires_authentication(tmp_path: Path) -> None:
    handler = _Handler(
        tmp_path=tmp_path, path="/admin/diagnostics/clear", service=None, password=None
    )
    handler.do_GET()
    assert captured_response(handler).status == HTTPStatus.SEE_OTHER
    handler.do_POST()
    assert captured_response(handler).status == HTTPStatus.SEE_OTHER


@pytest.mark.parametrize(
    "sentinel",
    [
        "access-token-fixture-sentinel",
        "refresh-token-fixture-sentinel",
        "authorization-code-fixture-sentinel",
        "pkce-verifier-fixture-sentinel",
    ],
)
def test_clear_diagnostics_audit_failure_does_not_repeat_delete(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    sentinel: str,
) -> None:
    handler = _Handler(tmp_path=tmp_path, path="/admin/diagnostics/clear", service=None)
    store = handler.diagnostic_store
    store.record(
        occurred_at=_NOW,
        severity=DiagnosticSeverity.INFO,
        component="engine",
        event_name="cycle_completed",
    )
    handler.do_GET()
    body = captured_response(handler).payload.decode()
    token = _clear_confirmation_token(body)

    def fail_record(**kwargs):
        raise PersistenceError(sentinel)

    logger = logging.getLogger("test.diagnostics.clear")
    handler.operational_diagnostics = OperationalDiagnostics(store, logger=logger)
    monkeypatch.setattr(store, "record", fail_record)
    handler._form = {"csrf_token": [token], "confirm": ["clear"]}
    handler.do_POST()
    response = captured_response(handler)
    assert response.status == HTTPStatus.SEE_OTHER
    assert response.extra_headers["Location"] == "/admin/diagnostics?notice=cleared-no-audit"
    assert sentinel.encode() not in response.payload
    assert sentinel not in str(response.extra_headers)
    assert store.list_events() == ()
    handler.do_POST()
    replay = captured_response(handler)
    assert replay.status == HTTPStatus.FORBIDDEN
    assert sentinel.encode() not in replay.payload
    handler.path = "/admin/diagnostics?notice=cleared-no-audit"
    handler.do_GET()
    notice = captured_response(handler).payload
    assert b"History cleared, but the audit event could not be recorded." in notice
    assert sentinel.encode() not in notice
    out, err = capsys.readouterr()
    assert "diagnostic_persistence_failed" in caplog.text
    assert sentinel not in out + err + caplog.text
    assert store.list_events() == ()


def test_scheduler_interval_admin_form_and_provider_free_save(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    handler = _Handler(tmp_path=tmp_path, path="/admin/", service=_service(tmp_path))
    config = _load_scheduler_interval(tmp_path, {"NEWS_PLAYLIST_INTERVAL_SECONDS": "900"})
    handler.scheduler_interval_config = config

    class NoCycle:
        def run_cycle(self) -> EngineCycleResult:
            pytest.fail("Cadence-only POST must not start a provider cycle")

    lifecycle = EngineLifecycleController(NoCycle(), interval=config.setting.interval)
    handler.engine_lifecycle = lifecycle
    handler.do_GET()
    body = captured_response(handler).payload.decode()
    assert_valid_admin_html(body)
    assert 'action="/admin/scheduler/interval"' not in body
    assert 'href="/admin/settings"' in body
    handler.path = "/admin/settings"
    handler.do_GET()
    body = captured_response(handler).payload.decode()
    assert_valid_admin_html(body)
    assert 'href="/admin/settings" aria-current="page"' in body
    assert "Scheduler interval: 900 seconds · Deployment environment" in body
    assert 'name="interval_seconds" min="60"' in body
    token = re.search(
        r'action="/admin/scheduler/interval" class="filter-form">\s*'
        r'<input type="hidden" name="csrf_token" value="([^"]+)"',
        body,
    )
    assert token is not None

    def unexpected_provider_state():
        pytest.fail("Cadence-only POST must not touch provider state")

    monkeypatch.setattr(handler, "_spotify_state", unexpected_provider_state)
    handler.path = "/admin/scheduler/interval"
    for invalid in ("59", "0", "abc", "2147483648"):
        handler._form = {"csrf_token": [token[1]], "interval_seconds": [invalid]}
        handler.do_POST()
        assert captured_response(handler).status == HTTPStatus.BAD_REQUEST
        assert not (tmp_path / INTERVAL_FILENAME).exists()

    handler._form = {"csrf_token": ["wrong"], "interval_seconds": ["1200"]}
    handler.do_POST()
    assert captured_response(handler).status == HTTPStatus.FORBIDDEN
    assert not (tmp_path / INTERVAL_FILENAME).exists()

    handler._form = {"csrf_token": [token[1]], "interval_seconds": ["1200"]}
    handler.inspection_hold = True
    handler.do_POST()
    assert captured_response(handler).status == HTTPStatus.LOCKED
    assert not (tmp_path / INTERVAL_FILENAME).exists()
    handler.inspection_hold = False
    handler.do_POST()
    response = captured_response(handler)
    assert response.status == HTTPStatus.SEE_OTHER
    assert response.extra_headers["Location"] == "/admin/settings?notice=scheduler-interval-saved"
    assert config.setting.seconds == 1200
    assert config.setting.source == "saved"
    assert lifecycle.interval == timedelta(seconds=1200)
    assert lifecycle.scheduler is None
    assert _load_scheduler_interval(tmp_path, {}).setting == config.setting
    event = handler.diagnostic_store.list_events()[0]
    assert event.event_name == "scheduler_interval_saved"
    assert event.details == {"interval_seconds": 1200, "outcome": "applied"}

    handler.do_POST()
    assert captured_response(handler).status == HTTPStatus.FORBIDDEN

    handler.path = response.extra_headers["Location"]
    handler.do_GET()
    assert "Scheduler interval saved locally." in captured_response(handler).payload.decode()
    body = captured_response(handler).payload.decode()
    assert "Scheduler interval: 1200 seconds · Saved setting" in body


def test_scheduler_interval_status_and_inspection_are_read_only(tmp_path: Path) -> None:
    handler = _Handler(tmp_path=tmp_path, path="/admin/", service=_service(tmp_path))
    handler.scheduler_interval_config = _load_scheduler_interval(tmp_path, {})
    handler.inspection_hold = True
    handler.path = "/admin/settings"
    handler.do_GET()
    body = captured_response(handler).payload.decode()
    assert "Scheduler interval: 600 seconds · Built-in default" in body
    assert "This installation is not production-ready" in body
    assert 'action="/admin/scheduler/interval"' not in body
    handler.path = "/"
    handler.do_GET()
    assert b"Scheduler interval: 600 seconds" in captured_response(handler).payload
    handler.path = "/admin/diagnostics"
    handler.do_GET()
    assert b"Scheduler interval: 600 seconds" in captured_response(handler).payload
    assert not (tmp_path / INTERVAL_FILENAME).exists()


def test_scheduler_interval_post_requires_session(tmp_path: Path) -> None:
    handler = _Handler(
        tmp_path=tmp_path, path="/admin/scheduler/interval", service=None, password=None
    )
    handler.scheduler_interval_config = _load_scheduler_interval(tmp_path, {})
    handler._form = {"csrf_token": ["wrong"], "interval_seconds": ["1200"]}
    handler.do_POST()
    assert captured_response(handler).status == HTTPStatus.SEE_OTHER
    assert not (tmp_path / INTERVAL_FILENAME).exists()


def test_scheduler_settings_requires_session_and_supports_spanish(tmp_path: Path) -> None:
    handler = _Handler(tmp_path=tmp_path, path="/admin/settings", service=None, password=None)
    handler.scheduler_interval_config = _load_scheduler_interval(tmp_path, {})
    handler.do_GET()
    assert captured_response(handler).status == HTTPStatus.SEE_OTHER

    handler = _Handler(tmp_path=tmp_path, path="/admin/settings", service=_service(tmp_path))
    handler.scheduler_interval_config = _load_scheduler_interval(tmp_path, {})
    cookie = handler.headers["Cookie"]
    handler.headers.replace_header("Cookie", f"{cookie}; news_playlist_language=es")
    handler.do_GET()
    body = captured_response(handler).payload.decode()
    assert_valid_admin_html(body)
    assert 'href="/admin/settings" aria-current="page">Ajustes' in body
    assert "Intervalo del motor: 600 segundos" in body
    handler.path = "/appearance?theme=green&view=settings"
    handler.do_GET()
    assert captured_response(handler).extra_headers["Location"] == "/admin/settings"


def test_playlist_overflow_is_visible_for_current_destination_after_restart(tmp_path: Path) -> None:
    service = _service(tmp_path)
    template = BUILTIN_CATALOG.playlist("spain_spanish_news")
    managed = service.activate(
        template_id=template.id,
        display_name=template.display_name,
        description=template.description,
        cover_id=template.cover_id,
        source_ids=template.default_source_ids,
        access_token="setup-token",
    )
    overflow = PlaylistOverflow(managed.destination.external_id, 125, _NOW, "blocked")

    def render(value: PlaylistOverflow, *, load_failed: bool = False) -> str:
        return render_managed_admin_page(
            snapshot=service.snapshot(),
            state=service.store.load(),
            catalog=BUILTIN_CATALOG,
            spotify_state=AuthorizationState.CONNECTED,
            csrf_token="csrf",
            last_cycle=None,
            playlist_overflows={(managed.id, value.destination_id): value},
            overflow_load_failed=load_failed,
            lan_mode=False,
        ).decode()

    body = render(overflow)
    assert_valid_admin_html(body)
    assert "Spotify playlist exceeds 100 items: 125" in body
    assert "Cleanup blocked" in body
    assert "Spotify playlist exceeds 100 items" not in render(
        replace(overflow, destination_id="old-destination")
    )
    assert "Playlist overflow status unavailable" not in body
    assert "Playlist overflow status unavailable" in render(
        replace(overflow, destination_id="old-destination"), load_failed=True
    )
