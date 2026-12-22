from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from _reconciliation import NOW, _desired, _FakeSpotify, _playlist

from news_bulletin_playlist.engine import (
    PlaylistCycleOutcome,
    _PhysicalPlaylistObservation,
    _with_playlist_overflow,
)
from news_bulletin_playlist.persistence import SQLiteStore
from news_bulletin_playlist.reconciliation import (
    ReconciliationEvidence,
    SpotifyReconciliationError,
    reconcile_spotify_playlist,
)
from news_bulletin_playlist.web_locale import web_locale
from news_bulletin_playlist.web_ui import playlist_overflow_warning


def test_physical_overflow_and_readback_reuse_existing_requests() -> None:
    playlist = _playlist("playlist")
    current = [f"spotify:episode:{index}" for index in range(125)]
    desired = _desired(playlist, *current[:100])
    client = _FakeSpotify({"playlist": current})
    counts: list[int] = []

    result = reconcile_spotify_playlist(
        client, playlist, desired, evidence=ReconciliationEvidence(observe_count=counts.append)
    )

    assert result.wrote
    assert counts == [125, 100]
    assert client.reads == [
        ("playlist", 50, 0),
        ("playlist", 50, 50),
        ("playlist", 1, 100),
        ("playlist", 50, 0),
        ("playlist", 50, 50),
        ("playlist", 1, 100),
    ]


def test_unavailable_overflow_slot_is_still_physically_counted() -> None:
    class UnavailableProbe(_FakeSpotify):
        def playlist_items(
            self, playlist_id: str, *, limit: int = 50, offset: int = 0
        ) -> dict[str, Any]:
            page = super().playlist_items(playlist_id, limit=limit, offset=offset)
            if offset == 100:
                page["items"] = [{"item": None}]
            return page

    playlist = _playlist("playlist")
    current = [f"spotify:episode:{index}" for index in range(101)]
    client = UnavailableProbe({"playlist": current})
    counts: list[int] = []
    result = reconcile_spotify_playlist(
        client,
        playlist,
        _desired(playlist, current[0]),
        evidence=ReconciliationEvidence(observe_count=counts.append),
    )
    assert result.wrote
    assert counts == [101, 1]


def test_inconsistent_overflow_page_cannot_supply_count() -> None:
    class InconsistentProbe(_FakeSpotify):
        def playlist_items(
            self, playlist_id: str, *, limit: int = 50, offset: int = 0
        ) -> dict[str, Any]:
            page = super().playlist_items(playlist_id, limit=limit, offset=offset)
            if offset == 100:
                page["total"] += 1
            return page

    playlist = _playlist("playlist")
    current = [f"spotify:episode:{index}" for index in range(125)]
    client = InconsistentProbe({"playlist": current})
    counts: list[int] = []
    with pytest.raises(SpotifyReconciliationError, match="pagination total changed"):
        reconcile_spotify_playlist(
            client,
            playlist,
            _desired(playlist, current[0]),
            evidence=ReconciliationEvidence(observe_count=counts.append),
        )
    assert counts == []
    assert client.writes == []


def test_warning_survives_restart_skip_failure_and_relink(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "state.sqlite3")
    store.initialize()
    playlist = _playlist("playlist")
    outcome = PlaylistCycleOutcome(playlist.id, False, 100, None, None, None)
    observation = _PhysicalPlaylistObservation()
    observation.record(125)
    failed = _with_playlist_overflow(store, outcome, playlist, observation, now=NOW)
    assert failed.overflow is not None
    assert failed.overflow.observed_count == 125
    assert failed.overflow.cleanup_state == "blocked"
    assert failed.overflow_observed_count == 125

    restarted = SQLiteStore(store.path)
    skipped = _with_playlist_overflow(
        restarted,
        replace(outcome, ok=True, applied_count=100, wrote=False, local_skip=True),
        playlist,
        _PhysicalPlaylistObservation(),
        now=NOW + timedelta(minutes=10),
    )
    assert skipped.overflow == failed.overflow
    assert skipped.overflow_observed_count is None
    assert skipped.overflow is not None
    with web_locale("es"):
        assert "supera los 100 elementos" in playlist_overflow_warning(skipped.overflow)

    relinked = replace(playlist, destination=replace(playlist.destination, external_id="other"))
    result = _with_playlist_overflow(
        restarted, outcome, relinked, _PhysicalPlaylistObservation(), now=NOW
    )
    assert result.overflow is None
    assert (
        restarted.playlist_overflows()[(playlist.id, playlist.destination.external_id)]
        == failed.overflow
    )
    other = _PhysicalPlaylistObservation()
    other.record(130)
    _with_playlist_overflow(restarted, outcome, relinked, other, now=NOW)
    returned = _with_playlist_overflow(
        restarted, outcome, playlist, _PhysicalPlaylistObservation(), now=NOW
    )
    assert returned.overflow == failed.overflow

    recovered = _PhysicalPlaylistObservation()
    recovered.record(100)
    result = _with_playlist_overflow(
        restarted,
        replace(outcome, ok=True, applied_count=100, wrote=True),
        playlist,
        recovered,
        now=NOW + timedelta(minutes=20),
    )
    assert result.overflow is None
    assert set(restarted.playlist_overflows()) == {(playlist.id, "other")}


def test_immediate_cleanup_preserves_diagnostic_evidence(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "state.sqlite3")
    store.initialize()
    playlist = _playlist("playlist")
    observation = _PhysicalPlaylistObservation()
    observation.record(110)
    observation.record(100)
    outcome = PlaylistCycleOutcome(playlist.id, True, 100, 100, True, NOW)
    result = _with_playlist_overflow(store, outcome, playlist, observation, now=NOW)
    assert result.overflow is None
    assert result.overflow_observed_count == 110
    assert result.overflow_cleared
