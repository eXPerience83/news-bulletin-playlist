"""Forward-only runtime and Admin share the installed v11 catalog and state."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
from _file_snapshots import snapshot_files as _files
from _legacy_dataset import legacy_root
from _legacy_dataset import migrated_root as _root

from news_bulletin_playlist.catalog import BUILTIN_CATALOG
from news_bulletin_playlist.effective_config import load_effective_config
from news_bulletin_playlist.managed_state import (
    PLAYLIST_ORDERING_SCHEMA_VERSION,
    ManagedState,
    ManagedStateError,
    ManagedStateStore,
)
from news_bulletin_playlist.models import OrderingPolicy
from news_bulletin_playlist.v11_managed_adapter import (
    ForwardOnlyManagedStateStore,
    open_managed_state_snapshot_readonly,
    open_managed_state_store,
    open_managed_state_store_readonly,
)
from news_bulletin_playlist.v11_operational_storage import (
    V11_AUTHORITY_FILENAME,
    V11_OPERATIONAL_FILENAME,
    V11OperationalStore,
)


@pytest.mark.parametrize("schema", [6, 7, 8, 9, 10])
def test_runtime_and_admin_use_exact_same_owned_state_after_upgrade(
    tmp_path: Path, schema: int
) -> None:
    root, preview = _root(tmp_path, schema)
    before = (root / "managed-state.json").read_bytes()
    effective = load_effective_config(root, {})
    assert effective == preview.original_runtime
    admin_store = open_managed_state_store(root)
    assert isinstance(admin_store, ForwardOnlyManagedStateStore)
    assert tuple(s.id for s in admin_store.catalog.sources) == tuple(
        s.id for s in preview.original_runtime.sources
    )
    original = admin_store.load_readonly()
    assert original == preview.original_state
    first = original.playlists[0]
    edited = replace(
        original,
        playlists=(replace(first, display_name="Live owned v11"), *original.playlists[1:]),
    )
    admin_store.save(edited)
    assert load_effective_config(root, {}) is not None
    assert open_managed_state_store(root).load() == edited
    assert (root / "managed-state.json").read_bytes() == before
    assert (root / V11_OPERATIONAL_FILENAME).exists()


def test_invalid_v11_blocks_legacy_reader_and_future_reupgrade(tmp_path: Path) -> None:
    root, _ = _root(tmp_path)
    assert load_effective_config(root, {}) is not None
    (root / V11_OPERATIONAL_FILENAME).write_bytes(b"broken v11")
    with pytest.raises(RuntimeError, match="invalid managed configuration"):
        load_effective_config(root, {})
    with pytest.raises(ManagedStateError, match="initialization"):
        open_managed_state_store(root)
    assert (root / "managed-state.json").exists()


def test_empty_first_run_goes_directly_to_v11_without_destination(tmp_path: Path) -> None:
    root = tmp_path / "empty"
    root.mkdir()
    assert load_effective_config(root, {}) is None
    store = open_managed_state_store(root)
    assert isinstance(store, ForwardOnlyManagedStateStore)
    assert store.load().playlists == ()
    assert store.load().sources == ()
    assert store.catalog.sources == ()
    assert store.catalog.playlists == ()
    assert (root / V11_OPERATIONAL_FILENAME).exists()
    assert not (root / "managed-state.json").exists()
    assert load_effective_config(root, {}) is None
    assert open_managed_state_store(root).load().playlists == ()


def test_missing_v11_after_activation_never_reimports_legacy(tmp_path: Path) -> None:
    root, _ = _root(tmp_path)
    assert load_effective_config(root, {}) is not None
    before = (root / "managed-state.json").read_bytes()
    assert (root / V11_AUTHORITY_FILENAME).is_file()
    (root / V11_OPERATIONAL_FILENAME).unlink()
    with pytest.raises(RuntimeError, match="invalid managed configuration"):
        load_effective_config(root, {})
    with pytest.raises(ManagedStateError, match="initialization"):
        open_managed_state_store(root)
    assert (root / "managed-state.json").read_bytes() == before
    assert not (root / V11_OPERATIONAL_FILENAME).exists()


def test_legacy_writers_and_readers_are_retired_after_cutover(tmp_path: Path) -> None:
    root, _ = _root(tmp_path)
    legacy = ManagedStateStore(root / "managed-state.json")
    before = legacy.path.read_bytes()
    assert open_managed_state_store(root).load().playlists
    with pytest.raises(ManagedStateError, match="retired"):
        legacy.save(ManagedState())
    with pytest.raises(ManagedStateError, match="retired"):
        legacy.load_readonly()
    assert legacy.path.read_bytes() == before


def test_stale_v11_writer_cannot_overwrite_newer_commit(tmp_path: Path) -> None:
    root, _ = _root(tmp_path)
    first = open_managed_state_store(root)
    second = open_managed_state_store(root)
    stale = second.load()
    current = first.load()
    first.save(
        replace(
            current,
            playlists=(
                replace(current.playlists[0], display_name="New"),
                *current.playlists[1:],
            ),
        )
    )
    with pytest.raises(ManagedStateError, match="could not be saved"):
        second.save(stale)
    assert open_managed_state_store(root).load().playlists[0].display_name == "New"


def test_fresh_install_never_materializes_bundled_source_presets(tmp_path: Path) -> None:
    root = tmp_path / "fresh"
    root.mkdir()
    store = open_managed_state_store(root)
    assert store.catalog.sources == ()
    assert store.catalog.playlists == ()
    assert store.load().sources == ()
    assert BUILTIN_CATALOG.sources
    assert open_managed_state_store(root).catalog.sources == ()


def test_unknown_occupied_root_must_not_be_reclaimed_fresh(tmp_path: Path) -> None:
    prior = tmp_path / "historical-data.sqlite3"
    prior.write_bytes(b"prior installation")
    with pytest.raises(ManagedStateError, match="initialization"):
        open_managed_state_store(tmp_path)
    assert prior.read_bytes() == b"prior installation"
    assert not (tmp_path / V11_OPERATIONAL_FILENAME).exists()


def test_historical_source_metadata_edit_survives_restart_without_detector_change(tmp_path: Path):
    from news_bulletin_playlist.managed_state import InstalledSource

    root, preview = _root(tmp_path)
    store = open_managed_state_store(root)
    assert isinstance(store, ForwardOnlyManagedStateStore)
    original = store.catalog.sources[0]
    original_runtime = preview.original_runtime
    before = (root / "managed-state.json").read_bytes()
    old_v11 = (root / V11_OPERATIONAL_FILENAME).read_bytes()
    stale = open_managed_state_store(root)
    edited = replace(
        InstalledSource.from_definition(original),
        display_name="Renamed owner station",
    )
    store.save_owner_source(edited)
    now = open_managed_state_store(root)
    assert now.catalog.sources[0].display_name == "Renamed owner station"
    assert now.catalog.sources[0].parser_id == original.parser_id
    assert now.catalog.sources[0].collection_filter_id == original.collection_filter_id
    assert now.catalog.sources[0].temporal_strategy == original.temporal_strategy
    assert (root / "managed-state.json").read_bytes() == before
    assert (root / V11_OPERATIONAL_FILENAME).read_bytes() != old_v11
    assert json.loads((root / V11_OPERATIONAL_FILENAME).read_bytes())["owner_revision"] == 1
    assert tuple(source.id for source in load_effective_config(root, {}).sources) == tuple(
        source.id for source in original_runtime.sources
    )
    assert open_managed_state_store(root).catalog.sources[0].display_name == "Renamed owner station"
    after = (root / V11_OPERATIONAL_FILENAME).read_bytes()
    with pytest.raises(ManagedStateError, match="could not be saved"):
        stale.save_owner_source(edited)
    assert (root / V11_OPERATIONAL_FILENAME).read_bytes() == after
    with pytest.raises(ManagedStateError, match="could not be saved"):
        store.save_owner_source(replace(edited, timezone="Atlantic/Canary"))
    assert (root / V11_OPERATIONAL_FILENAME).read_bytes() == after


def test_ordering_override_survives_v11_owner_restart_without_changing_frozen_data(tmp_path):
    root, _ = _root(tmp_path)
    store = open_managed_state_store(root)
    original = store.load()
    legacy = (root / "managed-state.json").read_bytes()
    before = json.loads((root / V11_OPERATIONAL_FILENAME).read_bytes())
    first = replace(original.playlists[0], ordering_override=OrderingPolicy.LATEST_PER_SOURCE_FIRST)
    edited = replace(
        original,
        schema_version=PLAYLIST_ORDERING_SCHEMA_VERSION,
        playlists=(first, *original.playlists[1:]),
    )
    store.save(edited)
    assert open_managed_state_store(root).load() == edited
    runtime = load_effective_config(root, {})
    assert runtime is not None
    assert runtime.playlists[0].ordering is OrderingPolicy.LATEST_PER_SOURCE_FIRST
    assert (root / "managed-state.json").read_bytes() == legacy
    after = json.loads((root / V11_OPERATIONAL_FILENAME).read_bytes())
    assert {k: v for k, v in before.items() if k != "managed_overlay"} == {
        k: v for k, v in after.items() if k != "managed_overlay"
    }
    restored = replace(
        edited, playlists=(replace(first, ordering_override=None), *edited.playlists[1:])
    )
    store = open_managed_state_store(root)
    store.save(restored)
    runtime = load_effective_config(root, {})
    assert runtime is not None
    assert runtime.playlists[0].ordering is OrderingPolicy.EDITION_AT_DESC


@pytest.mark.parametrize("damage", [None, "missing", "invalid", "symlink"])
def test_existing_v11_never_reenters_legacy_conversion(tmp_path, monkeypatch, damage):
    root, _ = legacy_root(tmp_path, 10)
    initial = V11OperationalStore(root).initialize_from_legacy()
    legacy = root / "managed-state.json"
    witness = legacy.read_bytes()
    marker = root / V11_AUTHORITY_FILENAME
    marker_bytes = marker.read_bytes()
    authority = root / V11_OPERATIONAL_FILENAME
    original = authority.read_bytes()

    def forbidden(*args, **kwargs):
        pytest.fail("An existing v11 authority reached the legacy conversion path")

    monkeypatch.setattr(V11OperationalStore, "initialize_from_legacy", forbidden)
    if damage is None:
        store = open_managed_state_store(root)
        assert store.load() == initial.managed_overlay
        assert store.catalog == initial.active_catalog
        assert authority.read_bytes() == original
    else:
        if damage == "invalid":
            authority.write_bytes(b"invalid")
        else:
            authority.unlink()
            if damage == "symlink":
                authority.symlink_to(legacy)
        with pytest.raises(ManagedStateError):
            open_managed_state_store(root)
        if damage == "invalid":
            assert authority.read_bytes() == b"invalid"
        elif damage == "symlink":
            assert authority.is_symlink()
        else:
            assert not authority.exists()
    assert legacy.read_bytes() == witness
    assert marker.read_bytes() == marker_bytes


@pytest.mark.parametrize("schema", [6, 7, 8, 9, 10])
def test_readonly_rejects_pre_v11_without_writes(tmp_path, schema):
    root, _ = legacy_root(tmp_path, schema)
    before = _files(root)
    for read in (open_managed_state_store_readonly, open_managed_state_snapshot_readonly):
        with pytest.raises(ManagedStateError, match="documented bridge"):
            read(root)
        assert _files(root) == before


@pytest.mark.parametrize("damage", ["empty", "missing", "corrupt", "symlink"])
def test_readonly_never_repairs_or_initializes_authority(tmp_path, damage):
    if damage == "empty":
        root = tmp_path
    else:
        root, _ = _root(tmp_path)
        authority = root / V11_OPERATIONAL_FILENAME
        if damage == "corrupt":
            authority.write_bytes(b"invalid")
        else:
            authority.unlink()
            if damage == "symlink":
                authority.symlink_to(root / "managed-state.json")
    before = _files(root)
    for read in (open_managed_state_store_readonly, open_managed_state_snapshot_readonly):
        with pytest.raises(ManagedStateError):
            read(root)
        assert _files(root) == before


@pytest.mark.parametrize("native", [False, True])
def test_readonly_snapshot_uses_current_authority_without_writes(tmp_path, monkeypatch, native):
    if native:
        root = tmp_path
        open_managed_state_store(root)
    else:
        root, _ = _root(tmp_path)
    expected = V11OperationalStore(root).load()
    before = _files(root)

    def forbidden(*args, **kwargs):
        pytest.fail("Read-only access attempted initialization or migration")

    monkeypatch.setattr(V11OperationalStore, "initialize_fresh", forbidden)
    monkeypatch.setattr(V11OperationalStore, "initialize_from_legacy", forbidden)
    store, state = open_managed_state_snapshot_readonly(root)
    assert state == expected.managed_overlay
    assert store.catalog == expected.active_catalog
    assert open_managed_state_store_readonly(root).load_readonly() == state
    assert _files(root) == before
