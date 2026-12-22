from __future__ import annotations

from datetime import UTC, datetime, timedelta

from news_bulletin_playlist.diagnostics_runtime import (
    _safe_operational_status_page,
    _safe_playlist_rows,
)
from news_bulletin_playlist.engine import (
    EngineCycleResult,
    OperationalStatus,
    PlaylistCycleOutcome,
    SourceCycleOutcome,
)
from news_bulletin_playlist.models import PlaylistId, SourceId
from news_bulletin_playlist.persistence import PlaylistOverflow
from news_bulletin_playlist.spotify.auth import AuthorizationState
from news_bulletin_playlist.web_ui import status_badge, web_preferences

NOW = datetime(2026, 9, 22, 20, 0, tzinfo=UTC)
SECRET = "public-page-secret-sentinel"


def _failed_status() -> OperationalStatus:
    cycle = EngineCycleResult(
        started_at=NOW,
        finished_at=NOW + timedelta(seconds=2),
        ok=False,
        sources=(
            SourceCycleOutcome(
                source_id=SourceId("rne"),
                ok=False,
                episode_count=12,
                refreshed=False,
                refresh_reason="change",
                api_request_count=0,
                last_detector_success_at=NOW - timedelta(minutes=2),
                last_catalogue_refresh_at=NOW - timedelta(hours=3),
                detector_ok=False,
                detector_changed=True,
                error=f"provider failed with {SECRET}",
            ),
        ),
        playlists=(
            PlaylistCycleOutcome(
                playlist_id=PlaylistId("spain_spanish_news"),
                ok=False,
                desired_count=8,
                applied_count=None,
                wrote=None,
                last_success_at=NOW - timedelta(minutes=12),
                error=f"destination failed with {SECRET}",
            ),
        ),
        error=f"cycle failed with {SECRET}",
    )
    status = OperationalStatus(configured=True)
    status.finish_cycle(cycle, next_run_at=NOW + timedelta(minutes=10))
    return status


def test_public_status_uses_modern_read_only_shell() -> None:
    payload = _safe_operational_status_page(
        ready=True,
        spotify_state=AuthorizationState.CONNECTED,
        status=OperationalStatus(configured=True),
        build_revision="test-build",
    ).decode()

    assert '<main id="main-content" tabindex="-1">' in payload
    assert '<a class="skip-link" href="#main-content">Skip to main content</a>' in payload
    assert 'class="hero"' in payload
    assert 'class="summary-grid"' in payload
    assert 'aria-labelledby="sources-heading"' in payload
    assert 'aria-labelledby="playlists-heading"' in payload
    assert 'href="/admin/">Administration</a>' in payload
    assert "prefers-color-scheme: light" in payload
    assert "Read-only status" in payload
    assert "Version" in payload
    assert "test-build" in payload
    assert "creating arbitrary new playlist templates is not available yet" in payload
    assert "Copyright (c) 2026 Roberto Ribes" in payload
    assert "<form" not in payload


def test_public_status_keeps_failure_details_sanitized() -> None:
    payload = _safe_operational_status_page(
        ready=True,
        spotify_state=AuthorizationState.CONNECTED,
        status=_failed_status(),
    ).decode()

    assert "Cycle needs attention" in payload
    for name in ("sources", "playlists"):
        assert f'<table aria-labelledby="{name}-heading">' in payload
        assert f'aria-describedby="{name}-scroll-hint"' in payload
        assert f'id="{name}-scroll-hint"' in payload
    assert payload.count('role="region" tabindex="0"') == 2
    assert payload.count("Scroll horizontally if needed to see all columns.") == 2
    assert "Failed — see admin diagnostics" in payload
    assert "<code>rne</code>" in payload
    assert "<code>spain_spanish_news</code>" in payload
    assert "8 desired / unverified verified" in payload
    assert SECRET not in payload


def test_status_badge_escapes_untrusted_label() -> None:
    badge = status_badge('<unsafe data-title="secret">', tone="danger")

    assert 'class="badge badge-danger"' in badge
    assert "&lt;unsafe data-title=&quot;secret&quot;&gt;" in badge
    assert '<unsafe data-title="secret">' not in badge


def test_public_theme_preferences_are_allowlisted_and_request_scoped() -> None:
    for cookie, label, css in (
        ("news_playlist_theme=dark", "Dark classic", "--accent: #8b7cff;"),
        ("news_playlist_theme=green", "Dark green", "--accent: #1ed760;"),
        ("news_playlist_theme=light", "Light", "color-scheme: light;"),
        ("news_playlist_theme=invalid", "System", "prefers-color-scheme: light"),
        (None, "System", "prefers-color-scheme: light"),
    ):
        with web_preferences(cookie):
            body = _safe_operational_status_page(
                ready=True, spotify_state=None, status=None
            ).decode()
            assert f"Theme: {label}" in body
            assert css in body
            assert "<form" not in body
            assert "<script" not in body
            if label != "System":
                assert "prefers-color-scheme: light" not in body
    body = _safe_operational_status_page(ready=True, spotify_state=None, status=None).decode()
    assert "Theme: System" in body


def test_spanish_public_status_keeps_ids_and_failure_details_safe() -> None:
    with web_preferences("news_playlist_language=es; news_playlist_theme=green"):
        body = _safe_operational_status_page(
            ready=True,
            spotify_state=AuthorizationState.CONNECTED,
            status=_failed_status(),
            inspection_hold=True,
        ).decode()
        assert '<html lang="es">' in body
        assert "Tus listas de noticias, siempre al día." in body
        assert "Saltar al contenido principal" in body
        hint = "Desplázate horizontalmente si es necesario para ver todas las columnas."
        assert body.count(hint) == 2
        assert "Tema: Oscuro verde" in body
        assert "Idioma: Español" in body
        assert "Modo de inspección activo:" in body
        assert "Escrituras en Spotify suspendidas" in body
        assert "Error — consulta los diagnósticos" in body
        assert "<code>rne</code>" in body
        assert "<code>spain_spanish_news</code>" in body
        assert SECRET not in body
    for cookie in (None, "news_playlist_language=unknown"):
        with web_preferences(cookie):
            body = _safe_operational_status_page(
                ready=True, spotify_state=None, status=None
            ).decode()
            assert '<html lang="en">' in body
            assert "Language: English" in body


def test_public_write_badges_distinguish_updates_from_no_changes() -> None:
    for wrote, label, tone in (
        (True, "updated", "accent"),
        (False, "unchanged", "muted"),
        (None, "—", "muted"),
    ):
        cycle = EngineCycleResult(
            started_at=NOW,
            finished_at=NOW,
            ok=True,
            sources=(),
            playlists=(
                PlaylistCycleOutcome(
                    playlist_id=PlaylistId("test"),
                    ok=True,
                    desired_count=8,
                    applied_count=8,
                    wrote=wrote,
                    last_success_at=NOW,
                ),
            ),
        )
        rows = _safe_playlist_rows(cycle)
        assert f'class="badge badge-{tone}" role="status">{label}</span>' in rows
        assert 'class="badge badge-success" role="status">Success</span>' in rows


def test_public_playlist_overflow_warns_independently_of_last_cycle_result() -> None:
    cycle = EngineCycleResult(
        started_at=NOW,
        finished_at=NOW,
        ok=True,
        sources=(),
        playlists=(
            PlaylistCycleOutcome(
                playlist_id=PlaylistId("spain_spanish_news"),
                ok=True,
                desired_count=100,
                applied_count=100,
                wrote=False,
                last_success_at=NOW,
                overflow=PlaylistOverflow("private-destination-id", 125, NOW, "pending"),
            ),
        ),
    )
    rows = _safe_playlist_rows(cycle)
    assert "Spotify playlist exceeds 100 items: 125" in rows
    assert "Cleanup pending" in rows
    assert "private-destination-id" not in rows
    assert "badge-warning" in rows
