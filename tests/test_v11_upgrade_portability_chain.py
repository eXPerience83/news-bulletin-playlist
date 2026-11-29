"""End-to-end legacy→v11→portable interchange, excluding Spotify destination recovery.

This is deliberately NOT a proof that imported ZIPs are live managed playlists:
the current supported importer creates local drafts without the old remote IDs.
"""

from __future__ import annotations

import socket
from dataclasses import replace
from pathlib import Path

import pytest
from _installed_fixtures import _installed
from _legacy_dataset import legacy_root
from _legacy_materialization_fixtures import _catalog_with_duration_exception, _legacy_state
from _portable_playlist_fixtures import standalone_projection

from news_bulletin_playlist.engine_runtime import ConfigurationSynchronization
from news_bulletin_playlist.managed_provisioning import ProvisioningJournal
from news_bulletin_playlist.managed_state import (
    InstalledSource,
    ManagedStateStore,
    compile_engine_config,
    effective_sources,
    source_definition,
)
from news_bulletin_playlist.playlist_bundle import inspect_playlist_bundle_v3
from news_bulletin_playlist.playlist_import import PlaylistImportError, PlaylistImportService
from news_bulletin_playlist.portable_playlists import PlaylistExportService, PortableCoverLoader
from news_bulletin_playlist.portable_sources import PortableSource, export_sources, parse_sources
from news_bulletin_playlist.source_import import SourceImportService, StaleSourceImport
from news_bulletin_playlist.v11_managed_adapter import open_managed_state_store
from news_bulletin_playlist.v11_operational_storage import V11OperationalStore


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def blocked(*args: object, **kwargs: object) -> None:
        pytest.fail("Portability acceptance must never contact Spotify or other networks")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)


@pytest.mark.parametrize("schema", [6, 7, 8, 9, 10])
def test_four_legacy_playlists_and_all_sources_remain_portable_after_v11(
    tmp_path: Path, schema: int
) -> None:
    donor, legacy = legacy_root(tmp_path, schema)
    original_legacy_json = (donor / "managed-state.json").read_bytes()
    original_private_files = {
        name: (donor / name).read_bytes()
        for name in ("oauth-private", "history.sqlite3", "pending-post.json")
    }

    # A single direct migration; the image's original catalogue is frozen in
    # /data and the existing runtime, source order and destination IDs survive.
    original_runtime = legacy.original_runtime
    V11OperationalStore(donor).initialize_from_legacy()
    store = open_managed_state_store(donor)
    assert store.catalog.sources
    assert store.load_readonly() == replace(legacy.original_state, sources=())
    assert tuple(s.id for s in effective_sources(store.catalog, store.load())) == tuple(
        s.id for s in original_runtime.sources
    )
    assert tuple(p.destination.external_id for p in store.load().playlists) == tuple(
        p.destination.external_id for p in legacy.original_state.playlists
    )

    synchronization = ConfigurationSynchronization()
    exporter = PlaylistExportService(store, synchronization, PortableCoverLoader(donor))

    # Read-only source JSON covers ALL effective sources, not only the ones
    # referenced by the four playlists; caller must save this separately.
    effective = effective_sources(store.catalog, store.load_readonly())
    source_json = export_sources(
        effective, built_in_ids={source.id for source in store.catalog.sources}
    )
    parsed = parse_sources(source_json)
    assert {source.source.id for source in parsed} == {source.id for source in effective}
    assert len(parsed) == 13

    archives: dict[str, bytes] = {}
    for playlist in legacy.original_state.playlists:
        identifier = str(playlist.id)
        fingerprint, _, identity = exporter.preparation("managed", identifier)
        assert identity is None
        assert exporter.prepare("managed", identifier, fingerprint, acknowledge_v9=True)
        _, archive = exporter.export("managed", identifier, version=3)
        bundle = inspect_playlist_bundle_v3(archive)
        assert bundle.playlist["kind"] == "managed"
        assert bundle.playlist["configuration"]["enabled"] is playlist.enabled
        assert bundle.playlist["source_ids"] == list(playlist.source_ids)
        for private_bytes in original_private_files.values():
            assert private_bytes not in archive
        assert playlist.destination.external_id.encode() not in archive
        archives[identifier] = archive

    assert len(archives) == 4
    assert (donor / "managed-state.json").read_bytes() == original_legacy_json
    for name, original_bytes in original_private_files.items():
        assert (donor / name).read_bytes() == original_bytes

    # A pristine v11 installation has zero built-in configured sources and
    # zero managed destinations; import the global sources and four ZIPs.
    recipient = tmp_path / "recipient"
    recipient.mkdir()
    restored = open_managed_state_store(recipient)
    assert restored.catalog.sources == ()
    assert restored.catalog.playlists == ()
    assert restored.load_readonly().playlists == ()
    target_sync = ConfigurationSynchronization()
    journal = ProvisioningJournal(recipient / "managed-playlist-provisioning.json")
    sources = SourceImportService(restored, target_sync, journal)
    source_preview = sources.preview(source_json)
    assert (
        sources.apply(
            source_json,
            source_preview.fingerprint,
            keep_local=frozenset(),
            confirm_v8=False,
        ).created
        == 13
    )
    playlists = PlaylistImportService(
        restored, target_sync, journal, PortableCoverLoader(recipient)
    )

    for archive in archives.values():
        preview = playlists.preview_linked(archive)
        assert not preview.blocked
        result = playlists.apply_linked(archive, preview.sources.fingerprint)
        assert result.current_draft_id

    before = {source.external_references[0].external_id: source for source in effective}
    after = {
        source.external_references[0].external_id: source
        for source in effective_sources(restored.catalog, restored.load_readonly())
    }
    assert set(before) == set(after)
    for show_id, original in before.items():
        assert replace(after[show_id], id=original.id) == original

    final = restored.load_readonly()
    assert len(final.templates) == len(archives)
    assert not final.sources
    assert len(restored.catalog.sources) == len(effective)
    assert not final.playlists  # Current portable import does NOT rebind Spotify.
    local_sources = {source.id: source for source in effective_sources(restored.catalog, final)}
    originals = {str(p.id): p for p in legacy.original_state.playlists}
    for identifier, archive in archives.items():
        bundle = inspect_playlist_bundle_v3(archive)
        original = originals[identifier]
        candidate = next(
            template
            for template in final.templates
            if template.portable_id == bundle.playlist["portable_id"]
        )
        assert candidate.display_name == original.display_name
        assert candidate.description == original.description
        assert candidate.retention_hours == original.retention_hours
        assert candidate.max_episodes == original.max_episodes
        assert candidate.min_duration_seconds == original.min_duration_seconds
        assert candidate.max_duration_seconds == original.max_duration_seconds
        assert tuple(
            local_sources[source_id].external_references[0].external_id
            for source_id in candidate.default_source_ids
        ) == tuple(
            next(s for s in effective if s.id == source_id).external_references[0].external_id
            for source_id in original.source_ids
        )
        assert playlists.covers.load(candidate.cover_id)[0] == bundle.jpeg


@pytest.mark.parametrize("schema", [6, 7, 8, 9, 10])
def test_four_direct_upgrade_zip_v3_imports_preserve_owner_template_closure_offline(
    tmp_path: Path, schema: int
) -> None:
    """Recover all four independently, including dormant owner policy, without Spotify."""
    donor, evidence = legacy_root(tmp_path, schema)
    before_legacy = (donor / "managed-state.json").read_bytes()
    V11OperationalStore(donor).initialize_from_legacy()
    store = open_managed_state_store(donor)
    exporter = PlaylistExportService(
        store, ConfigurationSynchronization(), PortableCoverLoader(donor)
    )
    original = evidence.original_state
    assert len(original.playlists) == 4

    archives = []
    for playlist in original.playlists:
        fingerprint, _, identity = exporter.preparation("managed", str(playlist.id))
        assert identity is None
        exporter.prepare("managed", str(playlist.id), fingerprint, acknowledge_v9=True)
        _, payload = exporter.export("managed", str(playlist.id), version=3)
        bundle = inspect_playlist_bundle_v3(payload)
        assert bundle.template is not None
        assert bundle.template_jpeg is not None
        assert bundle.template_attribution is not None
        assert bundle.playlist["source_ids"] == list(playlist.source_ids)
        assert playlist.destination.external_id.encode() not in payload
        archives.append((playlist, bundle, payload))
    assert len(archives) == 4
    assert (donor / "managed-state.json").read_bytes() == before_legacy

    recipient = tmp_path / "recipient-v2"
    recipient.mkdir()
    fresh = open_managed_state_store(recipient)
    assert not fresh.catalog.sources and not fresh.catalog.playlists
    import_service = PlaylistImportService(
        fresh,
        ConfigurationSynchronization(),
        ProvisioningJournal(recipient / "managed-playlist-provisioning.json"),
        PortableCoverLoader(recipient),
    )
    created = []
    for original_playlist, bundle, payload in archives:
        preview = import_service.preview_linked(payload)
        assert not preview.blocked, preview.reason
        assert preview.owner_template is not None
        assert len(preview.owner_template.duration_policy.exceptions) == len(
            bundle.template.duration_policy.exceptions
        )
        result = import_service.apply_linked(payload, preview.sources.fingerprint)
        assert result.created_sources == preview.sources.creates
        created.append(result)
        assert not fresh.load_readonly().playlists
        # A restored ZIP may never acquire an old or a new Spotify destination.
        assert (
            original_playlist.destination.external_id.encode()
            not in (recipient / "managed-state-v11.json").read_bytes()
        )

    assert len(fresh.catalog.playlists) == 4
    assert len({item.owner_template_id for item in fresh.load_readonly().templates}) == 4
    assert sum(item.created_sources for item in created) == len(fresh.catalog.sources)
    assert not fresh.load_readonly().playlists
    effective = {
        source.id: source for source in effective_sources(fresh.catalog, fresh.load_readonly())
    }
    by_template = {item.id: item for item in fresh.catalog.playlists}
    drafts = fresh.load_readonly().templates
    assert len(drafts) == 4

    for (original_playlist, original_bundle, _), result in zip(archives, created, strict=True):
        draft = next(item for item in drafts if str(item.id) == result.current_draft_id)
        owner = by_template[draft.owner_template_id]
        historical = original_bundle.template
        assert historical is not None
        assert draft.display_name == original_playlist.display_name
        assert draft.description == original_playlist.description
        assert draft.retention_hours == original_playlist.retention_hours
        assert draft.max_episodes == original_playlist.max_episodes
        assert draft.min_duration_seconds == original_playlist.min_duration_seconds
        assert draft.max_duration_seconds == original_playlist.max_duration_seconds
        assert len(owner.duration_policy.exceptions) == len(historical.duration_policy.exceptions)
        assert tuple(
            (e.id, e.max_seconds, e.edition_local_time, e.edition_local_time.fold)
            for e in owner.duration_policy.exceptions
        ) == tuple(
            (e.id, e.max_seconds, e.edition_local_time, e.edition_local_time.fold)
            for e in historical.duration_policy.exceptions
        )
        donor_sources = {
            source.id: source for source in effective_sources(store.catalog, store.load_readonly())
        }
        assert tuple(
            effective[id_].external_references for id_ in owner.default_source_ids
        ) == tuple(donor_sources[id_].external_references for id_ in historical.default_source_ids)
        assert import_service.covers.load(draft.cover_id)[0] == original_bundle.jpeg
        assert import_service.covers.load(owner.cover_id)[0] == original_bundle.template_jpeg


def test_linked_v3_reuses_promoted_historical_custom_source_with_original_identity(
    tmp_path: Path,
) -> None:
    """A legacy custom station is reused by ZIP v3 from the owner catalog, not duplicated."""
    donor_parent = tmp_path / "donor-dataset"
    recipient_parent = tmp_path / "recipient-dataset"
    donor_parent.mkdir()
    recipient_parent.mkdir()
    donor, _ = legacy_root(donor_parent, 10)
    recipient, _ = legacy_root(recipient_parent, 10)
    station = _installed()
    for root, selected in ((donor, True), (recipient, False)):
        old = ManagedStateStore(root / "managed-state.json")
        state = old.load_readonly()
        playlists = (
            (
                replace(
                    state.playlists[0],
                    source_ids=(*state.playlists[0].source_ids, station.id),
                ),
                *state.playlists[1:],
            )
            if selected
            else state.playlists
        )
        old.save(replace(state, sources=(station,), playlists=playlists))
    original_recipient = (recipient / "managed-state.json").read_bytes()
    V11OperationalStore(donor).initialize_from_legacy()
    V11OperationalStore(recipient).initialize_from_legacy()
    donor_store = open_managed_state_store(donor)
    exporter = PlaylistExportService(
        donor_store, ConfigurationSynchronization(), PortableCoverLoader(donor)
    )
    playlist_id = str(donor_store.load_readonly().playlists[0].id)
    fingerprint, _, identity = exporter.preparation("managed", playlist_id)
    assert identity is None
    exporter.prepare("managed", playlist_id, fingerprint, acknowledge_v9=True)
    _, archive = exporter.export("managed", playlist_id, version=3)
    bundle = inspect_playlist_bundle_v3(archive)
    assert station.spotify_show_id in {
        record.source.external_references[0].external_id
        for record in bundle.sources
        if isinstance(record, PortableSource)
    }

    restored = open_managed_state_store(recipient)
    before = restored.load_readonly()
    assert before.sources == ()
    assert len(before.playlists) == 4
    assert station.id in {source.id for source in restored.catalog.sources}
    importer = PlaylistImportService(
        restored,
        ConfigurationSynchronization(),
        ProvisioningJournal(recipient / "managed-playlist-provisioning.json"),
        PortableCoverLoader(recipient),
    )
    plan = importer.preview_linked(archive)
    historical = next(
        row for row in plan.sources.rows if row.spotify_show_id == station.spotify_show_id
    )
    assert historical.status == "identical"
    assert historical.local_id == station.id
    assert not plan.blocked
    assert before.schema_version == 10
    assert plan.sources.schema_version == 10
    authority = recipient / "managed-state-v11.json"
    original_authority = authority.read_bytes()
    with pytest.raises(PlaylistImportError, match="schema v11"):
        importer.apply_linked(archive, plan.sources.fingerprint)
    assert authority.read_bytes() == original_authority
    result = importer.apply_linked(archive, plan.sources.fingerprint, confirm_schema=True)
    assert result.created_sources == 0
    assert restored.load_readonly().schema_version == 11
    assert restored.load_readonly().playlists == before.playlists
    assert len(restored.catalog.sources) == 14
    assert sum(source.id == station.id for source in restored.catalog.sources) == 1
    assert (recipient / "managed-state.json").read_bytes() == original_recipient


@pytest.mark.parametrize("schema", [6, 7, 8, 9, 10])
def test_linked_v3_round_trip_keeps_nonempty_historical_duration_exception_and_show_identity(
    tmp_path: Path, schema: int
) -> None:
    """A dormant exact-time override is real data, not an empty 0 == 0 assertion."""
    catalog = _catalog_with_duration_exception()
    donor = tmp_path / "donor"
    donor.mkdir()
    legacy = _legacy_state(schema, catalog)
    ManagedStateStore(donor / "managed-state.json", catalog=catalog).save(legacy)
    old_bytes = (donor / "managed-state.json").read_bytes()
    old_runtime = compile_engine_config(catalog, legacy)
    migrated = V11OperationalStore(donor).initialize_from_legacy(catalog=catalog)
    assert migrated.runtime == old_runtime
    store = open_managed_state_store(donor)
    playlist_id = str(legacy.playlists[0].id)
    original_template = catalog.playlist(legacy.playlists[0].template_id)
    original_exception = original_template.duration_policy.exceptions
    assert len(original_exception) == 1
    assert original_exception[0].edition_local_time.fold == 1

    exporter = PlaylistExportService(
        store, ConfigurationSynchronization(), PortableCoverLoader(donor)
    )
    fingerprint, _, portable_id = exporter.preparation("managed", playlist_id)
    if portable_id is None:
        exporter.prepare("managed", playlist_id, fingerprint, acknowledge_v9=True)
    _, archive = exporter.export("managed", playlist_id, version=3)
    bundle = inspect_playlist_bundle_v3(archive)
    assert bundle.template is not None
    assert bundle.template.duration_policy.exceptions == original_exception
    assert (donor / "managed-state.json").read_bytes() == old_bytes

    recipient = tmp_path / "recipient"
    recipient.mkdir()
    restored = open_managed_state_store(recipient)
    importer = PlaylistImportService(
        restored,
        ConfigurationSynchronization(),
        ProvisioningJournal(recipient / "managed-playlist-provisioning.json"),
        PortableCoverLoader(recipient),
    )
    plan = importer.preview_linked(archive)
    assert not plan.blocked, plan.reason
    result = importer.apply_linked(archive, plan.sources.fingerprint)
    template = next(t for t in restored.catalog.playlists if str(t.id) == result.owner_template_id)
    assert len(template.duration_policy.exceptions) == 1
    mapped = template.duration_policy.exceptions[0]
    assert mapped.id == original_exception[0].id
    assert mapped.max_seconds == original_exception[0].max_seconds
    assert mapped.edition_local_time == original_exception[0].edition_local_time
    assert mapped.edition_local_time.fold == 1
    donor_source = next(
        s
        for s in effective_sources(store.catalog, store.load_readonly())
        if s.id == original_exception[0].source_id
    )
    recovered_source = next(s for s in restored.catalog.sources if s.id == mapped.source_id)
    assert recovered_source.external_references == donor_source.external_references
    assert recovered_source.parser_id == donor_source.parser_id
    assert recovered_source.collection_filter_id == donor_source.collection_filter_id
    assert not restored.load_readonly().playlists


def test_json_preview_rejects_retired_id_aba_before_source_id_changes(tmp_path: Path) -> None:
    """An install/delete between preview and apply invalidates the visible source mapping."""
    root = tmp_path / "owner-intake"
    root.mkdir()
    store = open_managed_state_store(root)
    journal = ProvisioningJournal(root / "managed-playlist-provisioning.json")
    importer = SourceImportService(store, ConfigurationSynchronization(), journal)
    source = source_definition(_installed())
    document = export_sources((source,))
    preview = importer.preview(document)
    intended_id = preview.rows[0].local_id
    assert intended_id is not None
    assert preview.rows[0].status == "create"

    # Complete ABA: same effective catalog, overlay and destination set,
    # but the old local ID is now permanently reserved for orphaned episodes.
    original = store.load_readonly()
    store.install_owner_sources((InstalledSource.from_definition(replace(source, id=intended_id)),))
    store.delete_owner_source(intended_id)
    assert store.load_readonly() == original
    assert store.catalog.sources == ()
    revised = importer.preview(document)
    assert revised.rows[0].local_id != intended_id
    assert revised.fingerprint != preview.fingerprint
    before = (root / "managed-state-v11.json").read_bytes()
    with pytest.raises(StaleSourceImport, match="Upload a new preview"):
        importer.apply(document, preview.fingerprint, keep_local=frozenset(), confirm_v8=False)
    assert (root / "managed-state-v11.json").read_bytes() == before


def test_zip_v3_preview_rejects_retired_id_aba_before_draft_commit(tmp_path: Path) -> None:
    """A standalone ZIP v3 cannot silently remap a source after a retirement ABA."""
    donor, legacy = legacy_root(tmp_path, 10)
    V11OperationalStore(donor).initialize_from_legacy()
    store = open_managed_state_store(donor)
    exporter = PlaylistExportService(
        store, ConfigurationSynchronization(), PortableCoverLoader(donor)
    )
    playlist_id = str(legacy.original_state.playlists[0].id)
    fingerprint, _, portable_id = exporter.preparation("managed", playlist_id)
    assert portable_id is None
    exporter.prepare("managed", playlist_id, fingerprint, acknowledge_v9=True)
    _, archive = exporter.export("managed", playlist_id, version=3)
    archive = standalone_projection(archive)

    target = tmp_path / "empty-target"
    target.mkdir()
    receiver = open_managed_state_store(target)
    importer = PlaylistImportService(
        receiver,
        ConfigurationSynchronization(),
        ProvisioningJournal(target / "managed-playlist-provisioning.json"),
        PortableCoverLoader(target),
    )
    preview = importer.preview(archive)
    row = next(item for item in preview.sources.rows if item.status == "create")
    assert row.local_id is not None
    initial = receiver.load_readonly()
    receiver.install_owner_sources(
        (InstalledSource.from_definition(replace(row.incoming, id=row.local_id)),)
    )
    receiver.delete_owner_source(row.local_id)
    assert receiver.load_readonly() == initial
    assert receiver.catalog.sources == ()
    current_preview = importer.preview(archive)
    assert current_preview.sources.fingerprint != preview.sources.fingerprint
    mapping = {item.spotify_show_id: item.local_id for item in current_preview.sources.rows}
    assert mapping[row.spotify_show_id] != row.local_id
    before = (target / "managed-state-v11.json").read_bytes()
    with pytest.raises(PlaylistImportError, match="changed"):
        importer.apply(
            archive,
            preview.sources.fingerprint,
            keep_local=frozenset(),
            confirm_schema=False,
        )
    assert (target / "managed-state-v11.json").read_bytes() == before
    assert not receiver.load_readonly().templates
