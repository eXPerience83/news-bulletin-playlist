"""Real engine/journal/reconciler paths cannot publish unproven source evidence."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest
from _catalogue_validation_fixtures import NOW, SOURCE, _item
from _reconciliation import _desired, _FakeSpotify, _playlist
from _source_refresh_fixtures import rows
from _spotify_catalogue import catalogue_page

import news_bulletin_playlist.engine as engine_module
from news_bulletin_playlist.catalog import BUILTIN_CATALOG
from news_bulletin_playlist.diagnostics import DiagnosticEventStore
from news_bulletin_playlist.engine import EngineRunner
from news_bulletin_playlist.engine_observability import InstrumentedEngineCycleRunner
from news_bulletin_playlist.models import EngineConfig, OrderingPolicy, SourceSelection
from news_bulletin_playlist.persistence import PersistenceError, SQLiteStore
from news_bulletin_playlist.reconciliation import SpotifyReconciliationError
from news_bulletin_playlist.runtime_diagnostics import OperationalDiagnostics
from news_bulletin_playlist.spotify.client import SpotifyApiError
from news_bulletin_playlist.spotify.first_catalogue import fetch_source_catalogue
from news_bulletin_playlist.spotify.first_models import RefreshReason
from news_bulletin_playlist.spotify.first_persistence import SpotifyFirstJournal
from news_bulletin_playlist.spotify.public_detector import (
    PublicDetector,
    PublicDetectorCycleSummary,
    PublicDetectorJournal,
    PublicEpisodeObservation,
    spotify_show_id,
)
from news_bulletin_playlist.spotify_backoff import ProviderAuthorizationSession


class Auth:
    def get_access_token(self, *, now=None):
        return "secret-token"

    def authorization_context(self):
        return "test-authorization"


class Detector:
    def observe_sources(self, sources, *, observed_at):
        ids = tuple(source.id for source in sources)
        return PublicDetectorCycleSummary(len(ids), len(ids), 0, 0, changed_source_ids=ids)


class Client(_FakeSpotify):
    def __init__(self, catalogues, destinations=None):
        super().__init__(destinations or {})
        self.catalogues = catalogues
        self.calls = []
        self.additions = []

    def add_playlist_items(self, playlist_id, uris, *, position=0):
        assert position == 0
        self.additions.append((playlist_id, list(uris)))
        self.states[playlist_id] = list(uris) + self.states.get(playlist_id, [])
        self.snapshot = f"snapshot-add-{len(self.additions)}"
        return {"snapshot_id": self.snapshot}

    def show_episodes(self, show_id, *, limit=50, offset=0):
        assert limit == 50
        self.calls.append((show_id, offset))
        items = self.catalogues[show_id]
        return catalogue_page(
            items[offset : offset + limit],
            offset=offset,
            total=len(items),
            next_url="next" if offset + limit < len(items) else None,
        )


def runner(tmp_path, client, *, sources=(SOURCE,), playlists=None):
    store = SQLiteStore(tmp_path / "state.sqlite3")
    store.initialize()
    journal = SpotifyFirstJournal(store)
    journal.initialize()
    detector_journal = PublicDetectorJournal(store)
    detector_journal.initialize()
    playlists = playlists or (
        replace(_playlist("dependent", source=str(SOURCE.id)), max_episodes=2),
    )
    return EngineRunner(
        EngineConfig(sources=sources, playlists=playlists),
        store,
        Auth(),
        Detector(),
        detector_journal,
        journal,
        client_factory=lambda token: client,
        clock=lambda: NOW,
    )


def seed(engine, client):
    source = SOURCE
    old_at = NOW - timedelta(hours=1)
    value = fetch_source_catalogue(client, source, now=old_at, cutoff=old_at - timedelta(days=2))
    engine.first_journal.apply_source_refresh(
        source,
        value,
        refreshed_at=old_at,
        reason=RefreshReason.BOOTSTRAP,
        detector_episode_id=None,
        coverage_cutoff_at=old_at - timedelta(days=2),
    )


@pytest.mark.parametrize("previous", [False, True])
def test_null_refresh_persists_known_evidence_blocks_caps_and_recovers(tmp_path, previous):
    show = spotify_show_id(SOURCE)
    client = Client(
        {show: [_item(1), _item(2), _item(3)]}, {"dependent": [f"spotify:episode:{3:022d}"]}
    )
    engine = runner(tmp_path, client)
    if previous:
        seed(engine, client)
    client.catalogues[show] = [_item(9), _item(1), None, _item(3)]
    original_destination = list(client.states["dependent"])
    for cycle in range(3):
        engine.clock = lambda cycle=cycle: NOW + timedelta(minutes=10 * cycle)
        result = engine.run_cycle()
        assert not result.sources[0].ok and result.sources[0].refreshed
        assert result.sources[0].null_item_count == 1
        assert result.sources[0].error == "coverage_unproven_null_slot"
        assert not result.playlists[0].ok
        assert result.playlists[0].blocked_source_ids == (SOURCE.id,)
        assert result.playlists[0].block_reason in {
            "partial_add_only",
            "coverage_unproven_null_slot",
        }
        assert client.writes == []
        assert client.states["dependent"][-1:] == original_destination
        assert len(client.additions) <= 1
        state = engine.first_journal.get_source_state(SOURCE.id)
        assert state is not None and not state.coverage_proven and not state.catalogue_complete
        assert state.api_episode_id is None
        ids = {row.spotify_episode_id for row in engine.first_journal.list_episodes()}
        assert f"{9:022d}" in ids
        if previous:
            assert f"{2:022d}" in ids  # Could be the episode hidden by the unknown slot.
        assert not engine._playlist_sources_ready(engine.config.playlists[0], now=engine.clock())
    assert len(client.calls) == (4 if previous else 3)
    assert len(client.additions) == 1
    assert client.additions[0] == ("dependent", [f"spotify:episode:{9:022d}"])
    client.catalogues[show] = [_item(9)]
    engine.clock = lambda: NOW + timedelta(minutes=40)
    recovered = engine.run_cycle()
    assert recovered.sources[0].ok and recovered.playlists[0].ok
    assert recovered.playlists[0].blocked_source_ids == ()
    assert recovered.playlists[0].block_reason is None
    assert client.writes == [("dependent", [f"spotify:episode:{9:022d}"])]
    assert engine._playlist_sources_ready(engine.config.playlists[0], now=engine.clock())
    assert {row.spotify_episode_id for row in engine.first_journal.list_episodes()} == {f"{9:022d}"}


def test_rne_shaped_nineteen_slot_catalogue_blocks_without_mutating(tmp_path):
    show = spotify_show_id(SOURCE)
    items = [_item(number) for number in range(1, 20)]
    items[17] = None  # The observed RNE shape: one-based provider position 18.
    client = Client({show: items}, {"dependent": [f"spotify:episode:{1:022d}"]})
    engine = runner(tmp_path, client)
    outcome = engine.run_cycle()
    assert client.calls == [(show, 0)]
    assert outcome.sources[0].episode_count == 18
    assert outcome.sources[0].null_item_count == 1
    assert outcome.playlists[0].blocked_source_ids == (SOURCE.id,)
    assert outcome.playlists[0].block_reason == "partial_add_capacity"
    assert not outcome.playlists[0].ok
    assert client.reads and not client.writes and not client.additions
    assert client.states["dependent"] == [f"spotify:episode:{1:022d}"]


def test_rne_nineteen_positions_add_only_without_removing_any_old_item(tmp_path):
    show = spotify_show_id(SOURCE)
    items = [_item(number) for number in range(1, 20)]
    items[17] = None
    existing = [f"spotify:episode:{number:022d}" for number in range(1, 18)]
    client = Client({show: items}, {"dependent": existing})
    playlist = replace(_playlist("dependent", source=str(SOURCE.id)), max_episodes=100)
    engine = runner(tmp_path, client, playlists=(playlist,))
    result = engine.run_cycle()
    assert result.sources[0].null_item_count == 1
    assert not result.sources[0].ok and not result.playlists[0].ok
    assert result.playlists[0].partial_added_count == 1
    assert result.playlists[0].block_reason == "partial_add_only"
    assert client.additions == [("dependent", [f"spotify:episode:{19:022d}"])]
    assert client.states["dependent"] == [f"spotify:episode:{19:022d}", *existing]
    assert client.writes == []
    assert not engine.first_journal.get_source_state(SOURCE.id).coverage_proven


def test_blocked_rne_diagnostic_has_source_reason_and_no_false_zero(tmp_path):
    show = spotify_show_id(SOURCE)
    client = Client({show: [_item(1), None]}, {"dependent": [f"spotify:episode:{1:022d}"]})
    engine = runner(tmp_path, client)
    store = DiagnosticEventStore(tmp_path / "diagnostics.sqlite3")
    store.initialize()
    result = InstrumentedEngineCycleRunner(
        engine,
        OperationalDiagnostics(store),
    ).run_cycle()
    assert not result.ok
    events = store.list_events()
    preserved = next(event for event in events if event.event_name == "destination_preserved")
    assert preserved.source_id == str(SOURCE.id)
    assert preserved.playlist_id == "dependent"
    assert preserved.details["failure_reason"] == "coverage_unproven_null_slot"
    assert preserved.details["blocked_source_count"] == 1
    assert preserved.details["write_decision"] == "preserved"
    assert "desired_count" not in preserved.details
    source_event = next(event for event in events if event.event_name == "source_state_preserved")
    assert source_event.details["null_item_count"] == 1
    assert not client.writes and not client.additions


def test_same_id_title_revision_refreshes_once_without_duplicate_or_write(tmp_path):
    show = spotify_show_id(SOURCE)
    original = _item(1)
    client = Client({show: [original]}, {"dependent": [f"spotify:episode:{1:022d}"]})
    engine = runner(tmp_path, client)
    diagnostics = DiagnosticEventStore(tmp_path / "revision-diagnostics.sqlite3")
    diagnostics.initialize()

    class Public:
        title = original["name"]
        oembed_calls = 0

        def observe_episode(self, source_id, show_id, *, observed_at):
            return PublicEpisodeObservation(
                source_id=source_id,
                spotify_show_id=show_id,
                episode_id=f"{1:022d}",
                episode_uri=f"spotify:episode:{1:022d}",
                title=self.title,
                name=self.title,
                release_date_raw=original["release_date"],
                duration_ms=original["duration_ms"],
                related_entity_uri=f"spotify:show:{show_id}",
                observed_at=observed_at,
            )

        def oembed_title(self, show_id):
            self.oembed_calls += 1
            return self.title

    public = Public()
    engine.public_detector = PublicDetector(
        engine.detector_journal, OperationalDiagnostics(diagnostics), client=public
    )
    engine.run_cycle()
    initial_writes = list(client.writes)
    initial_additions = list(client.additions)
    assert len(client.calls) == 1
    public.title = original["name"] + " (Updated)"
    engine.clock = lambda: NOW + timedelta(minutes=10)
    engine.run_cycle()
    assert len(client.calls) == 1
    engine.clock = lambda: NOW + timedelta(minutes=20)
    engine.run_cycle()  # Official catalogue still stale.
    assert len(client.calls) == 2
    state = engine.detector_journal.get(SOURCE.id, show)
    assert state is not None and state.revision_pending_at is not None
    client.catalogues[show] = [{**original, "name": public.title}]
    engine.clock = lambda: NOW + timedelta(minutes=30)
    engine.run_cycle()
    assert len(client.calls) == 2
    engine.clock = lambda: NOW + timedelta(minutes=80)
    engine.run_cycle()
    assert len(client.calls) == 3
    state = engine.detector_journal.get(SOURCE.id, show)
    assert state is not None and state.revision_pending_at is None
    episodes = engine.first_journal.list_episodes()
    assert len(episodes) == 1 and episodes[0].title == public.title
    assert episodes[0].first_seen_at == NOW
    assert public.oembed_calls == 1
    revision_events = [
        event
        for event in diagnostics.list_events()
        if event.event_name.startswith("public_detector_title_revision")
    ]
    assert [event.details["detector_outcome"] for event in reversed(revision_events)] == [
        "title_revision",
        "title_revision_refresh",
        "title_revision_refresh",
    ]
    assert client.writes == initial_writes and client.additions == initial_additions
    engine.clock = lambda: NOW + timedelta(minutes=90)
    engine.run_cycle()
    assert len(client.calls) == 3


def test_shared_unproven_source_blocks_both_destinations_but_not_independent(tmp_path):
    independent = BUILTIN_CATALOG.sources[1]
    show = spotify_show_id(SOURCE)
    other_show = spotify_show_id(independent)
    playlists = tuple(
        replace(_playlist(name, source=str(source.id)), max_episodes=2)
        for name, source in (
            ("dependent-a", SOURCE),
            ("dependent-b", SOURCE),
            ("independent", independent),
        )
    )
    client = Client({show: [_item(9), None], other_show: [_item(1)]})
    engine = runner(tmp_path, client, sources=(SOURCE, independent), playlists=playlists)
    result = engine.run_cycle()
    assert [outcome.ok for outcome in result.playlists] == [False, False, True]
    assert [outcome.blocked_source_ids for outcome in result.playlists] == [
        (SOURCE.id,),
        (SOURCE.id,),
        (),
    ]
    assert client.writes == [("independent", [f"spotify:episode:{1:022d}"])]
    assert client.additions == [
        ("dependent-a", [f"spotify:episode:{9:022d}"]),
        ("dependent-b", [f"spotify:episode:{9:022d}"]),
    ]
    assert [outcome.partial_added_count for outcome in result.playlists] == [1, 1, 0]
    assert client.calls == [(show, 0), (other_show, 0)]


def test_original_split_commit_failure_window_is_closed_in_real_engine(tmp_path, monkeypatch):
    show = spotify_show_id(SOURCE)
    client = Client({show: [_item(1), _item(2), _item(3)]})
    engine = runner(tmp_path, client)
    seed(engine, client)
    before = rows(engine.store.path)
    client.catalogues[show] = [_item(9), _item(1), None, _item(3)]

    def fail(*args, **kwargs):
        raise PersistenceError("injected failure after source episodes/history before trust")

    monkeypatch.setattr(engine.first_journal, "_record_refresh", fail)
    result = engine.run_cycle()
    assert not result.sources[0].refreshed
    assert rows(engine.store.path) == before
    assert all(f"spotify:episode:{9:022d}" not in uris for _, uris in client.writes)
    assert engine.first_journal.get_source_state(SOURCE.id).coverage_proven


def test_stale_escalation_null_demotes_authority_and_does_not_retry_write(tmp_path):
    show = spotify_show_id(SOURCE)
    client = Client({show: [_item(1), _item(2), _item(3)]})
    engine = runner(tmp_path, client)
    seed(engine, client)
    client.catalogues[show] = [_item(9), None]
    playlist = engine.config.playlists[0]
    exc = SpotifyReconciliationError("stale desired item")
    exc.__cause__ = SpotifyApiError(400, "secret-provider-body")
    result = engine._stale_rejection_retry(
        playlist,
        _desired(playlist, f"spotify:episode:{3:022d}"),
        client,
        ProviderAuthorizationSession("secret-token", "test-authorization"),
        exc,
        now=NOW,
    )
    assert result is None and client.writes == []
    assert not engine.first_journal.get_source_state(SOURCE.id).coverage_proven
    assert not engine._playlist_sources_ready(playlist, now=NOW)
    assert {row.spotify_episode_id for row in engine.first_journal.list_episodes()} == {
        f"{i:022d}" for i in (1, 2, 3, 9)
    }


@pytest.mark.parametrize("verification", ["exact", "pending", "degraded"])
def test_destination_verification_cannot_bypass_unproven_source(
    tmp_path, monkeypatch, verification
):
    from news_bulletin_playlist.snapshot_pending import (
        PendingSnapshotConfirmation,
        PendingSnapshotJournal,
    )
    from news_bulletin_playlist.spotify.first_desired import desired_fingerprint

    show = spotify_show_id(SOURCE)
    client = Client({show: [_item(9), None]})
    engine = runner(tmp_path, client)
    playlist = engine.config.playlists[0]
    fingerprint = desired_fingerprint((f"spotify:episode:{9:022d}",))
    if verification == "pending":
        pending = PendingSnapshotJournal(engine.store)
        pending.set(
            PendingSnapshotConfirmation(
                playlist.id,
                playlist.destination.external_id,
                "before",
                "expected",
                fingerprint,
                NOW,
                NOW + timedelta(hours=1),
                True,
            )
        )
    elif verification == "exact":
        engine.first_journal.record_destination_verification(
            playlist.id,
            destination_id=playlist.destination.external_id,
            desired_fingerprint=fingerprint,
            verified_at=NOW,
        )
    else:
        engine.first_journal.record_degraded_destination_verification(
            playlist.id,
            destination_id=playlist.destination.external_id,
            desired_fingerprint=fingerprint,
            verified_at=NOW,
        )

    def forbidden(*args, **kwargs):
        raise AssertionError(
            "unproven source must block before destination verification/reconciliation"
        )

    monkeypatch.setattr(engine, "_destination_skip_evidence", forbidden)
    result = engine.run_cycle()
    assert not result.playlists[0].ok
    assert client.writes == []
    if verification == "pending":
        assert client.additions == [] and client.reads == []
        assert pending.get(playlist.id) is not None
    else:
        assert client.additions == [("dependent", [f"spotify:episode:{9:022d}"])]


def test_regular_and_stale_paths_use_one_catalogue_refresh_helper(tmp_path, monkeypatch):
    show = spotify_show_id(SOURCE)
    client = Client({show: [_item(1), _item(2)]})
    engine = runner(tmp_path, client)
    applied = []
    original_apply = engine._apply_source_catalogue_refresh

    def record_apply(source, snapshot, **kwargs):
        applied.append((kwargs["reason"], snapshot.null_item_count))
        return original_apply(source, snapshot, **kwargs)

    monkeypatch.setattr(engine, "_apply_source_catalogue_refresh", record_apply)

    initial = engine.run_cycle()
    assert initial.sources[0].ok
    assert applied == [(RefreshReason.BOOTSTRAP, 0)]
    writes_before = list(client.writes)

    client.catalogues[show] = [_item(9), None]
    playlist = engine.config.playlists[0]
    exc = SpotifyReconciliationError("stale desired item")
    exc.__cause__ = SpotifyApiError(400, "secret-provider-body")
    retry = engine._stale_rejection_retry(
        playlist,
        _desired(playlist, f"spotify:episode:{1:022d}"),
        client,
        ProviderAuthorizationSession("secret-token", "test-authorization"),
        exc,
        now=NOW + timedelta(minutes=10),
    )

    assert retry is None
    assert applied == [
        (RefreshReason.BOOTSTRAP, 0),
        (RefreshReason.STALE_ESCALATION, 1),
    ]
    assert client.writes == writes_before
    state = engine.first_journal.get_source_state(SOURCE.id)
    assert state is not None and not state.coverage_proven
    assert state.api_episode_id is None


@pytest.mark.parametrize("has_null", [False, True])
@pytest.mark.parametrize("fail_commit", [False, True])
def test_shared_refresh_helper_orders_warning_commit_and_detector_marker(
    tmp_path, monkeypatch, has_null, fail_commit
):
    show = spotify_show_id(SOURCE)
    items = [_item(1), None] if has_null else [_item(1)]
    client = Client({show: items})
    engine = runner(tmp_path, client)
    cutoff = NOW - timedelta(days=2)
    snapshot = fetch_source_catalogue(client, SOURCE, now=NOW, cutoff=cutoff)
    events = []
    original_apply = engine.first_journal.apply_source_refresh
    original_mark = engine.detector_journal.mark_catalogue_refresh

    def warn(*args, **kwargs):
        assert kwargs["null_item_count"] == 1
        events.append("warning")

    def apply(*args, **kwargs):
        events.append("persist")
        if fail_commit:
            raise PersistenceError("injected source refresh failure")
        return original_apply(*args, **kwargs)

    def mark(*args, **kwargs):
        events.append("marker")
        return original_mark(*args, **kwargs)

    monkeypatch.setattr(engine_module, "emit_catalogue_null_slots", warn)
    monkeypatch.setattr(engine.first_journal, "apply_source_refresh", apply)
    monkeypatch.setattr(engine.detector_journal, "mark_catalogue_refresh", mark)

    if fail_commit:
        with pytest.raises(PersistenceError, match="injected source refresh failure"):
            engine._apply_source_catalogue_refresh(
                SOURCE,
                snapshot,
                now=NOW,
                reason=RefreshReason.CHANGE,
                detector_episode_id=None,
                cutoff=cutoff,
            )
    else:
        removed = engine._apply_source_catalogue_refresh(
            SOURCE,
            snapshot,
            now=NOW,
            reason=RefreshReason.CHANGE,
            detector_episode_id=None,
            cutoff=cutoff,
        )
        assert removed == 0

    assert events == (
        (["warning"] if has_null else []) + ["persist"] + ([] if fail_commit else ["marker"])
    )
    state = engine.first_journal.get_source_state(SOURCE.id)
    if fail_commit:
        assert state is None
    else:
        assert state is not None and state.coverage_proven is not has_null


def test_latest_per_source_partial_preserves_history_until_authoritative_recovery(tmp_path):
    high, low = sorted((SOURCE, BUILTIN_CATALOG.sources[1]), key=lambda item: item.id, reverse=True)
    high_show = spotify_show_id(high)
    low_show = spotify_show_id(low)

    def uri(number):
        return f"spotify:episode:{number:022d}"

    # Existing remote order deliberately differs from the complete target.
    existing = [uri(2), uri(5), uri(1)]
    client = Client(
        {
            high_show: [_item(4), _item(3), None, _item(2), _item(1)],
            low_show: [_item(6), _item(5)],
        },
        {"dependent": existing},
    )
    playlist = replace(
        _playlist("dependent", source=str(high.id)),
        source_selection=SourceSelection((high.id, low.id)),
        ordering=OrderingPolicy.LATEST_PER_SOURCE_FIRST,
    )
    engine = runner(tmp_path, client, sources=(high, low), playlists=(playlist,))
    partial = engine.run_cycle()
    assert not partial.playlists[0].ok
    assert partial.playlists[0].block_reason == "partial_add_only"
    assert partial.playlists[0].partial_added_count == 3
    assert client.writes == []
    assert len(client.additions) == 1
    assert set(client.additions[0][1]) == {uri(3), uri(4), uri(6)}
    assert client.states["dependent"][-len(existing) :] == existing

    # The same observations become authoritative; only now may the engine
    # replace the sequence and interleave the newest bulletin per source.
    client.catalogues[high_show] = [_item(4), _item(3), _item(2), _item(1)]
    engine.clock = lambda: NOW + timedelta(minutes=10)
    recovered = engine.run_cycle()
    expected = [uri(4), uri(6), uri(3), uri(2), uri(1), uri(5)]
    assert recovered.playlists[0].ok
    assert client.writes == [("dependent", expected)]
    assert client.states["dependent"] == expected
    assert len(client.additions) == 1

    engine.clock = lambda: NOW + timedelta(minutes=20)
    repeated = engine.run_cycle()
    assert repeated.playlists[0].ok
    assert repeated.playlists[0].desired_fingerprint == recovered.playlists[0].desired_fingerprint
    assert client.writes == [("dependent", expected)]
    assert len(client.additions) == 1


@pytest.mark.parametrize("count", [3, 125])
def test_partial_source_reports_physical_overflow_only_above_100(tmp_path, count):
    show = spotify_show_id(SOURCE)
    destination = [f"spotify:episode:{number:022d}" for number in range(200, 200 + count)]
    client = Client(
        {show: [_item(9), _item(1), None, _item(3)]}, {"dependent": destination}
    )
    engine = runner(tmp_path, client)
    result = engine.run_cycle()
    outcome = result.playlists[0]
    assert not outcome.ok
    assert client.states["dependent"] == destination
    assert not client.writes and not client.additions
    if count > 100:
        assert outcome.overflow is not None
        assert outcome.overflow.observed_count == count
        assert outcome.overflow.cleanup_state == "blocked"
        assert outcome.overflow_observed_count == count
        assert client.reads == [("dependent", 50, 0), ("dependent", 50, 50), ("dependent", 1, 100)]
    else:
        assert outcome.overflow is None
        assert outcome.overflow_observed_count is None
        assert client.reads == [("dependent", 50, 0)]
