"""Lossless, read-only linked ZIP v3 import planning for an empty v11 owner installation."""

from __future__ import annotations

import http.client
import json
import re
from dataclasses import replace
from datetime import time

import pytest
from _admin_http import csrf as _csrf
from _admin_http import login as _login
from _admin_http import request as _request
from _html import assert_valid_admin_html
from _multipart import import_upload as _multipart
from _native_v11_fixtures import old_empty_v11_bytes
from _playlist_template_fixtures import _draft
from _portable_playlist_fixtures import UUID, _service, legacy_archive, rewrite
from _source_admin_http_fixtures import _server

import news_bulletin_playlist.playlist_bundle as bundle_codec
from news_bulletin_playlist.catalog import BUILTIN_CATALOG, BuiltInCatalog
from news_bulletin_playlist.custom_cover_assets import CustomCoverAssetStore
from news_bulletin_playlist.custom_playlist_templates import LocalPlaylistTemplate
from news_bulletin_playlist.engine_runtime import ConfigurationSynchronization
from news_bulletin_playlist.managed_provisioning import ProvisioningJournal
from news_bulletin_playlist.managed_state import (
    PLAYLIST_ORDERING_SCHEMA_VERSION,
    InstalledSource,
    ManagedState,
    ManagedStateError,
    QuarantinedPlaylistTemplate,
    activate_template,
)
from news_bulletin_playlist.models import (
    DurationPolicy,
    DurationPolicyException,
    OrderingPolicy,
    PlaylistId,
)
from news_bulletin_playlist.playlist_bundle import PlaylistBundleError, inspect_playlist_bundle_v3
from news_bulletin_playlist.playlist_import import PlaylistImportError, PlaylistImportService
from news_bulletin_playlist.portable_playlists import (
    PlaylistExportService,
    PortableCoverLoader,
    playlist_bundle,
)
from news_bulletin_playlist.v11_managed_adapter import open_managed_state_store
from news_bulletin_playlist.v11_operational_codec import parse_v11_operational
from news_bulletin_playlist.v11_operational_storage import (
    V11_OPERATIONAL_FILENAME,
    V11OperationalStore,
    V11StoreError,
)


def _donor(tmp_path, *, different_cover=False, version=3, ordering=False):
    template = BUILTIN_CATALOG.playlists[0]
    first, last = template.default_source_ids[0], template.default_source_ids[-1]
    first_exception = DurationPolicyException("active", first, time(2, 15, 0, 123456, fold=1), 3600)
    dormant = DurationPolicyException("dormant", last, time(13, 30, fold=1), 2700)
    template = replace(
        template,
        duration_policy=DurationPolicy(
            default_max_seconds=1800, exceptions=(first_exception, dormant)
        ),
    )
    donor_root = tmp_path / "donor"
    donor_root.mkdir()
    catalog = BuiltInCatalog(BUILTIN_CATALOG.sources, (template,))
    playlist = replace(
        activate_template(template, "SECRET-SPOTIFY-LINK"),
        portable_id=UUID,
        source_ids=(first,),
        max_duration_seconds=3000,
        cover_id=(BUILTIN_CATALOG.playlists[1].cover_id if different_cover else template.cover_id),
    )
    if ordering:
        playlist = replace(playlist, ordering_override=OrderingPolicy.LATEST_PER_SOURCE_FIRST)
    service = _service(
        donor_root,
        ManagedState(
            schema_version=PLAYLIST_ORDERING_SCHEMA_VERSION if version == 3 else 9,
            playlists=(playlist,),
        ),
        catalog=catalog,
    )
    data = service.export("managed", str(playlist.id))[1]
    return (data if version == 3 else legacy_archive(data, version)), template


def _receiver(tmp_path, *, old_overlay=False):
    root = tmp_path / "receiver"
    root.mkdir()
    if old_overlay:
        path = root / V11_OPERATIONAL_FILENAME
        path.write_bytes(old_empty_v11_bytes())
        path.chmod(0o600)
    store = open_managed_state_store(root)
    service = PlaylistImportService(
        store,
        ConfigurationSynchronization(),
        ProvisioningJournal(root / "provisioning.json"),
        PortableCoverLoader(root),
    )
    return root, store, service


def test_linked_v3_plan_restores_dormant_source_and_fold_without_writes(tmp_path):
    data, template = _donor(tmp_path)
    root, store, importer = _receiver(tmp_path)
    assert store.catalog.sources == () and store.catalog.playlists == ()
    baseline = (root / V11_OPERATIONAL_FILENAME).read_bytes()
    first = importer.preview_linked(data)
    assert not first.blocked
    assert first.owner_template is not None
    assert first.selected_source_ids is not None
    assert first.sources.creates == len(template.default_source_ids)
    assert len(first.selected_source_ids) == 1
    assert first.owner_template.id.startswith("custom_")
    assert set(first.owner_template.default_source_ids) == {
        row.local_id for row in first.sources.rows
    }
    assert len(first.owner_template.duration_policy.exceptions) == 2
    assert first.owner_template.duration_policy.exceptions[1].edition_local_time.fold == 1
    assert (
        first.owner_template.duration_policy.exceptions[0].edition_local_time.microsecond == 123456
    )
    assert all(
        e.source_id in first.owner_template.default_source_ids
        for e in first.owner_template.duration_policy.exceptions
    )
    assert first == importer.preview_linked(data)
    assert (root / V11_OPERATIONAL_FILENAME).read_bytes() == baseline
    assert store.load_readonly().playlists == ()


def test_linked_v3_plan_blocks_source_metadata_collision_without_write(tmp_path):
    data, template = _donor(tmp_path)
    root, store, importer = _receiver(tmp_path)
    from news_bulletin_playlist.managed_state import InstalledSource

    first = next(
        source for source in BUILTIN_CATALOG.sources if source.id == template.default_source_ids[0]
    )
    store.install_owner_sources((replace(InstalledSource.from_definition(first), enabled=False),))
    before = (root / V11_OPERATIONAL_FILENAME).read_bytes()
    plan = importer.preview_linked(data)
    assert plan.blocked and plan.sources.conflicts
    assert plan.owner_template is None
    assert plan.selected_source_ids is None
    assert (root / V11_OPERATIONAL_FILENAME).read_bytes() == before


def test_linked_v3_import_commits_full_owner_and_current_projection_atomically(tmp_path):
    data, template = _donor(tmp_path)
    root, store, importer = _receiver(tmp_path)
    before = (root / V11_OPERATIONAL_FILENAME).read_bytes()
    plan = importer.preview_linked(data)
    result = importer.apply_linked(data, plan.sources.fingerprint)
    assert result.created_sources == len(template.default_source_ids)
    assert result.owner_template_id != result.current_draft_id
    assert not result.recovered
    assert (root / V11_OPERATIONAL_FILENAME).read_bytes() != before
    assert not (root / "managed-state.json").exists()
    reopened = open_managed_state_store(root)
    state = reopened.load_readonly()
    assert state.playlists == ()
    assert state.sources == ()
    assert len(state.templates) == 1
    assert state.templates[0].id == result.current_draft_id
    assert state.templates[0].portable_id == UUID
    assert state.templates[0].owner_template_id == result.owner_template_id
    assert state.templates[0].max_duration_seconds == 3000
    assert len(state.templates[0].default_source_ids) == 1
    assert len(state.templates[0].duration_exceptions) == 1
    assert len(reopened.catalog.sources) == len(template.default_source_ids)
    assert len(reopened.catalog.playlists) == 1
    owner_template = reopened.catalog.playlists[0]
    assert owner_template.id == result.owner_template_id
    assert len(owner_template.default_source_ids) == len(template.default_source_ids)
    assert len(owner_template.duration_policy.exceptions) == 2
    assert owner_template.duration_policy.exceptions[1].edition_local_time.fold == 1
    assert owner_template.duration_policy.exceptions[0].edition_local_time.microsecond == 123456
    assert owner_template.default_source_ids[-1] not in state.templates[0].default_source_ids
    original_by_show = {s.external_references[0].external_id: s for s in BUILTIN_CATALOG.sources}
    for restored in reopened.catalog.sources:
        show = restored.external_references[0].external_id
        expected = original_by_show[show]
        assert restored.parser_id == expected.parser_id
        assert restored.collection_filter_id == expected.collection_filter_id
        assert restored.temporal_strategy == expected.temporal_strategy
        assert restored.timezone == expected.timezone
    v11 = parse_v11_operational((root / V11_OPERATIONAL_FILENAME).read_bytes())
    assert len(v11.owner_inventory.cover_attributions) == 1
    covers = CustomCoverAssetStore(root / "custom-covers")
    assert covers.load(owner_template.cover_id)
    assert covers.load(state.templates[0].cover_id)
    assert importer.preview_linked(data).blocked


def test_linked_v3_apply_refuses_stale_preview_without_installing_artwork(tmp_path):
    data, _ = _donor(tmp_path)
    root, store, importer = _receiver(tmp_path)
    plan = importer.preview_linked(data)
    # Fresh v11 already stores schema 11; make a real unrelated durable edit.
    store.install_owner_sources((InstalledSource.from_definition(BUILTIN_CATALOG.sources[0]),))
    before = (root / V11_OPERATIONAL_FILENAME).read_bytes()
    with pytest.raises(PlaylistImportError, match="changed"):
        importer.apply_linked(data, plan.sources.fingerprint)
    assert (root / V11_OPERATIONAL_FILENAME).read_bytes() == before
    assert not (root / "custom-covers").exists()


def test_linked_v3_failed_cas_cannot_publish_partial_sources_or_templates(tmp_path, monkeypatch):
    data, _ = _donor(tmp_path)
    root, store, importer = _receiver(tmp_path)
    plan = importer.preview_linked(data)
    before = (root / V11_OPERATIONAL_FILENAME).read_bytes()

    def fail_before_commit(*_args, **_kwargs):
        raise ManagedStateError("synthetic interrupted CAS")

    monkeypatch.setattr(store, "save_owner_bundle", fail_before_commit)
    with pytest.raises(PlaylistImportError, match="not committed"):
        importer.apply_linked(data, plan.sources.fingerprint)
    assert (root / V11_OPERATIONAL_FILENAME).read_bytes() == before
    reopened = open_managed_state_store(root)
    assert not reopened.catalog.sources
    assert not reopened.catalog.playlists
    assert not reopened.load_readonly().templates
    assert not (root / "managed-state.json").exists()


def test_linked_v3_reexport_restored_draft_preserves_owner_closure_on_second_install(tmp_path):
    original, historical = _donor(tmp_path, different_cover=True)
    root, store, importer = _receiver(tmp_path)
    first = importer.preview_linked(original)
    first_result = importer.apply_linked(original, first.sources.fingerprint)
    exporter = PlaylistExportService(
        store, ConfigurationSynchronization(), PortableCoverLoader(root)
    )
    identity, outgoing = exporter.export("draft", first_result.current_draft_id, version=3)
    assert identity == UUID
    parsed = inspect_playlist_bundle_v3(outgoing)
    assert parsed.playlist["kind"] == "draft"
    assert parsed.template is not None
    assert len(parsed.template.default_source_ids) == len(historical.default_source_ids)
    assert len(parsed.template.duration_policy.exceptions) == 2
    assert len(parsed.playlist["source_ids"]) == 1
    before = inspect_playlist_bundle_v3(original)
    assert before.jpeg != before.template_jpeg
    assert parsed.jpeg == before.jpeg
    assert parsed.template_jpeg == before.template_jpeg
    assert parsed.template_attribution == before.template_attribution
    assert b"SECRET-SPOTIFY-LINK" not in outgoing

    separate = tmp_path / "second"
    separate.mkdir()
    _root_2, store_2, importer_2 = _receiver(separate)
    second = importer_2.preview_linked(outgoing)
    assert not second.blocked
    second_result = importer_2.apply_linked(outgoing, second.sources.fingerprint)
    assert second_result.created_sources == len(historical.default_source_ids)
    assert len(store_2.catalog.playlists[0].duration_policy.exceptions) == 2
    assert len(store_2.load_readonly().templates[0].default_source_ids) == 1
    assert store_2.load_readonly().templates[0].owner_template_id == second_result.owner_template_id


def test_linked_v3_owner_template_cannot_be_deleted_while_current_draft_references_it(tmp_path):
    data, _historical = _donor(tmp_path)
    root, store, importer = _receiver(tmp_path)
    plan = importer.preview_linked(data)
    result = importer.apply_linked(data, plan.sources.fingerprint)
    before = (root / V11_OPERATIONAL_FILENAME).read_bytes()
    with pytest.raises(ManagedStateError, match="could not be deleted"):
        store.delete_owner_template(PlaylistId(result.owner_template_id))
    assert (root / V11_OPERATIONAL_FILENAME).read_bytes() == before
    assert store.load_readonly().templates[0].owner_template_id == result.owner_template_id


def test_linked_v3_reassignment_duration_edits_and_source_toggle_preserve_original_owner(tmp_path):
    data, historical = _donor(tmp_path)
    root, store, importer = _receiver(tmp_path)
    plan = importer.preview_linked(data)
    result = importer.apply_linked(data, plan.sources.fingerprint)
    reopened = open_managed_state_store(root)
    original_owner = reopened.catalog.playlists[0]
    assert len(original_owner.duration_policy.exceptions) == 2
    current = reopened.load_readonly()
    restored = current.templates[0]
    edited = replace(
        restored,
        default_source_ids=original_owner.default_source_ids,
        max_duration_seconds=2000,
        duration_exceptions=original_owner.duration_policy.exceptions,
    )
    reopened.save(replace(current, templates=(edited,)))
    assert reopened.load_readonly().templates[0].owner_template_id == result.owner_template_id
    owned_source = reopened.catalog.sources[0]
    from news_bulletin_playlist.managed_state import InstalledSource

    reopened.save_owner_source(
        replace(InstalledSource.from_definition(owned_source), enabled=False)
    )
    disabled = open_managed_state_store(root)
    assert not disabled.catalog.sources[0].enabled
    assert disabled.catalog.sources[0].parser_id == owned_source.parser_id
    assert disabled.catalog.playlists[0].duration_policy.exceptions == (
        original_owner.duration_policy.exceptions
    )
    disabled.save_owner_source(
        replace(InstalledSource.from_definition(disabled.catalog.sources[0]), enabled=True)
    )
    assert open_managed_state_store(root).catalog.sources[0].enabled

    exporter = PlaylistExportService(
        disabled, ConfigurationSynchronization(), PortableCoverLoader(root)
    )
    outgoing = exporter.export("draft", result.current_draft_id, version=3)[1]
    parsed = inspect_playlist_bundle_v3(outgoing)
    assert parsed.template is not None
    assert parsed.template.duration_policy == original_owner.duration_policy
    assert parsed.playlist["duration_policy"]["max_seconds"] == 2000
    assert len(parsed.playlist["source_ids"]) == len(historical.default_source_ids)
    assert len(parsed.exceptions) == 2
    assert parsed.template.id == original_owner.id
    assert (root / "managed-state.json").exists() is False


def test_linked_v3_quarantined_portable_uuid_cannot_be_reinstalled(tmp_path):
    data, _ = _donor(tmp_path)
    root, store, importer = _receiver(tmp_path)
    state = store.load_readonly()
    quarantined = QuarantinedPlaylistTemplate(
        source_index=0,
        reason="invalid_definition",
        raw_json=json.dumps({"id": "custom_bad", "portable_id": UUID}, sort_keys=True),
    )
    store.save(replace(state, quarantined_templates=(quarantined,)))
    before = (root / V11_OPERATIONAL_FILENAME).read_bytes()
    plan = importer.preview_linked(data)
    assert plan.blocked
    assert "identity" in plan.reason.lower()
    assert (root / V11_OPERATIONAL_FILENAME).read_bytes() == before


def test_linked_v3_restore_sorts_current_draft_with_existing_unrelated_draft(tmp_path):
    data, historical = _donor(tmp_path)
    _root, store, importer = _receiver(tmp_path)
    unrelated_source = next(
        s for s in BUILTIN_CATALOG.sources if s.id not in historical.default_source_ids
    )
    existing = LocalPlaylistTemplate(
        id=PlaylistId("custom_zzzz_existing"),
        display_name="Existing local draft",
        description="",
        default_source_ids=(unrelated_source.id,),
        cover_id="custom_default",
    )
    state = store.load_readonly()
    store.install_owner_sources(
        (InstalledSource.from_definition(unrelated_source),),
        overlay=replace(state, templates=(existing,)),
    )
    plan = importer.preview_linked(data)
    assert not plan.blocked
    result = importer.apply_linked(data, plan.sources.fingerprint)
    assert tuple(t.id for t in store.load_readonly().templates) == tuple(
        sorted((existing.id, result.current_draft_id))
    )
    assert len(store.catalog.sources) == len(historical.default_source_ids) + 1
    assert unrelated_source.id in {source.id for source in store.catalog.sources}


def test_linked_v3_post_commit_durability_error_refreshes_adapter(tmp_path, monkeypatch):
    data, _ = _donor(tmp_path)
    root, store, importer = _receiver(tmp_path)
    preview = importer.preview_linked(data)
    real_save = store._owner.save_owner_inventory

    def publish_then_raise(*args, **kwargs):
        real_save(*args, **kwargs)
        # On disk, the owner inventory has changed; the facade remains stale.
        assert store.catalog.sources == ()
        raise V11StoreError("synthetic error after fsync")

    monkeypatch.setattr(store._owner, "save_owner_inventory", publish_then_raise)
    result = importer.apply_linked(data, preview.sources.fingerprint)
    assert result.recovered
    assert store.catalog.playlists
    assert store.catalog.sources
    assert store.load_readonly().templates[0].owner_template_id == result.owner_template_id
    assert (root / V11_OPERATIONAL_FILENAME).is_file()


def test_linked_v3_activated_managed_playlist_keeps_owner_and_current_cover_credit(tmp_path):
    original, historical = _donor(tmp_path, different_cover=True)
    root, store, importer = _receiver(tmp_path)
    preview = importer.preview_linked(original)
    importer.apply_linked(original, preview.sources.fingerprint)
    state = store.load_readonly()
    linked = state.templates[0]
    activated = replace(
        activate_template(linked.as_playlist_template(), "NOT-A-REAL-DESTINATION"),
        portable_id="123e4567-e89b-42d3-a456-426614174001",
    )
    store.save(replace(state, playlists=(activated,)))
    exporter = PlaylistExportService(
        store, ConfigurationSynchronization(), PortableCoverLoader(root)
    )
    output = exporter.export("managed", str(activated.id), version=3)[1]
    restored = inspect_playlist_bundle_v3(output)
    first = inspect_playlist_bundle_v3(original)
    assert restored.template is not None
    assert restored.template.duration_policy.default_max_seconds == (
        first.template.duration_policy.default_max_seconds
    )
    assert tuple(
        (e.id, e.edition_local_time.isoformat(), e.edition_local_time.fold, e.max_seconds)
        for e in restored.template.duration_policy.exceptions
    ) == tuple(
        (e.id, e.edition_local_time.isoformat(), e.edition_local_time.fold, e.max_seconds)
        for e in first.template.duration_policy.exceptions
    )
    assert len(restored.template.default_source_ids) == len(historical.default_source_ids)
    assert restored.jpeg == first.jpeg
    assert restored.template_jpeg == first.template_jpeg
    assert restored.playlist["cover"]["attribution"] == first.playlist["cover"]["attribution"]
    assert restored.template_attribution == first.template_attribution
    assert b"NOT-A-REAL-DESTINATION" not in output


def test_linked_v3_multiple_playlists_reuse_identical_owner_sources_without_duplication(tmp_path):
    first_zip, original_template = _donor(tmp_path)

    def second_playlist_identity(manifest, _entries):
        manifest["playlist"]["portable_id"] = "123e4567-e89b-42d3-a456-426614174002"
        manifest["playlist"]["display_name"] = "Another managed playlist using same stations"

    second_zip = rewrite(first_zip, second_playlist_identity)
    _root, store, importer = _receiver(tmp_path)
    first_plan = importer.preview_linked(first_zip)
    assert not first_plan.blocked
    first_result = importer.apply_linked(first_zip, first_plan.sources.fingerprint)
    assert first_result.created_sources == len(original_template.default_source_ids)
    first_ids = tuple(source.id for source in store.catalog.sources)
    next_plan = importer.preview_linked(second_zip)
    assert not next_plan.blocked
    assert next_plan.sources.creates == 0
    assert all(row.status in {"identical", "reuse"} for row in next_plan.sources.rows)
    second_result = importer.apply_linked(second_zip, next_plan.sources.fingerprint)
    assert second_result.created_sources == 0
    assert tuple(source.id for source in store.catalog.sources) == first_ids
    assert len(store.catalog.playlists) == 2
    assert len(store.load_readonly().templates) == 2
    assert store.load_readonly().playlists == ()
    assert {t.owner_template_id for t in store.load_readonly().templates} == {
        first_result.owner_template_id,
        second_result.owner_template_id,
    }
    assert not _root.joinpath("managed-state.json").exists()


def _v2_http_preview(server, cookie, document, *, version=3):
    """Session-bound ZIP v3 multipart preview, using the actual Admin handler."""
    upload = _request(server, "GET", "/admin/playlists/import", cookie=cookie)[2]
    media_type, body = _multipart(_csrf(upload), document, media_type="application/zip")
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    connection.request(
        "POST",
        f"/admin/playlists/import/v{version}/preview",
        body=body,
        headers={"Cookie": cookie, "Content-Type": media_type},
    )
    response = connection.getresponse()
    output = response.status, response.read()
    connection.close()
    return output


def _v2_http_confirmation(page, *, confirm=True):
    match = re.search(rb'name="preview_id" value="([A-Za-z0-9_-]+)"', page)
    assert match is not None
    values = {
        "csrf_token": _csrf(page),
        "preview_id": match.group(1).decode(),
        "action": "apply",
    }
    if confirm:
        values["confirm"] = "1"
    return values


def test_v3_admin_preview_offline_apply_and_inspection_hold(tmp_path):
    document, template = _donor(tmp_path, ordering=True)
    root, store, _importer = _receiver(tmp_path)
    with _server(root) as (server, client, _legacy):
        handler = server.RequestHandlerClass
        managed_service = handler.managed_admin_service
        source_service = handler.source_admin_service
        assert managed_service is not None and source_service is not None
        managed_service.store = source_service.store = store
        managed_service.catalog = source_service.catalog = store.catalog
        cookie = _login(server)

        original = (root / V11_OPERATIONAL_FILENAME).read_bytes()
        status, preview = _v2_http_preview(server, cookie, document)
        assert status == 200, preview
        assert_valid_admin_html(preview.decode())
        assert b"Apply offline ZIP v3 import" in preview
        assert b"complete duration exceptions" in preview
        assert b"Spotify" in preview
        assert (root / V11_OPERATIONAL_FILENAME).read_bytes() == original
        assert not client.calls

        # An absent explicit confirmation cannot mutate the owner inventory.
        status, _, body = _request(
            server,
            "POST",
            "/admin/playlists/import/v3/linked/apply",
            cookie=cookie,
            form=_v2_http_confirmation(preview, confirm=False),
        )
        assert status == 400, body
        assert (root / V11_OPERATIONAL_FILENAME).read_bytes() == original

        status, preview = _v2_http_preview(server, cookie, document)
        assert status == 200, preview
        status, _, result = _request(
            server,
            "POST",
            "/admin/playlists/import/v3/linked/apply",
            cookie=cookie,
            form=_v2_http_confirmation(preview),
        )
        assert status == 200, result
        assert_valid_admin_html(result.decode())
        assert b"ZIP v3 offline import complete" in result
        assert b"Spotify was not contacted" in result
        assert len(store.catalog.sources) == len(template.default_source_ids)
        assert len(store.catalog.playlists) == 1
        assert not store.load_readonly().playlists
        draft = store.load_readonly().templates[0]
        assert draft.owner_template_id is not None
        assert not client.calls

        # No duplicate owner playlist or source is installed by a second upload.
        after = (root / V11_OPERATIONAL_FILENAME).read_bytes()
        status, duplicate = _v2_http_preview(server, cookie, document)
        assert status == 200, duplicate
        assert b"Portable identity already exists" in duplicate
        assert b"Apply offline ZIP v3 import" not in duplicate
        assert (root / V11_OPERATIONAL_FILENAME).read_bytes() == after

        # A held process can display this imported draft but cannot write it
        # or even stage a new ZIP preview.
        handler.inspection_hold = True
        try:
            status, _, held = _request(
                server,
                "GET",
                "/admin/playlists/imported/edit?id=" + str(draft.id),
                cookie=cookie,
            )
            assert status == 200
            assert b"Startup inspection hold is active" in held
            upload = _request(server, "GET", "/admin/playlists/import", cookie=cookie)[2]
            assert b"Startup inspection hold is active" in upload
            assert b"Playlist imports and Spotify writes are locked" in upload
            assert b"required disabled" in upload
            media_type, body = _multipart(_csrf(upload), document, media_type="application/zip")
            connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            connection.request(
                "POST",
                "/admin/playlists/import/v3/preview",
                body=body,
                headers={"Cookie": cookie, "Content-Type": media_type},
            )
            response = connection.getresponse()
            assert response.status == 423
            response.read()
            connection.close()
            assert (root / V11_OPERATIONAL_FILENAME).read_bytes() == after
            status, _, diagnostics = _request(server, "GET", "/admin/diagnostics", cookie=cookie)
            assert status == 200
            assert b"Startup inspection hold is active" in diagnostics
            assert b"not production-ready" in diagnostics
        finally:
            handler.inspection_hold = False


def test_v3_legacy_overlay_v9_requires_explicit_schema_ack_over_http(tmp_path):
    data, _ = _donor(tmp_path, ordering=True)
    root = tmp_path / "old-receiver"
    root.mkdir()
    from news_bulletin_playlist.managed_state import ManagedStateStore

    ManagedStateStore(root / "managed-state.json").save(ManagedState(schema_version=9))
    V11OperationalStore(root).initialize_from_legacy()
    store = open_managed_state_store(root)
    assert store.load_readonly().schema_version == 9
    with _server(root) as (server, client, _unused):
        handler = server.RequestHandlerClass
        managed = handler.managed_admin_service
        sources = handler.source_admin_service
        assert managed is not None and sources is not None
        managed.store = sources.store = store
        managed.catalog = sources.catalog = store.catalog
        cookie = _login(server)
        before = (root / V11_OPERATIONAL_FILENAME).read_bytes()
        covers = root / "custom-covers"
        before_covers = {
            path.relative_to(covers): path.read_bytes()
            for path in covers.rglob("*")
            if path.is_file()
        }

        status, page = _v2_http_preview(server, cookie, data)
        assert status == 200
        assert b'name="ack_schema"' in page
        assert b"schema v11" in page
        status, _, rejected = _request(
            server,
            "POST",
            "/admin/playlists/import/v3/linked/apply",
            cookie=cookie,
            form=_v2_http_confirmation(page),
        )
        assert status == 409 and b"schema v11" in rejected
        assert (root / V11_OPERATIONAL_FILENAME).read_bytes() == before
        assert {
            path.relative_to(covers): path.read_bytes()
            for path in covers.rglob("*")
            if path.is_file()
        } == before_covers

        status, page = _v2_http_preview(server, cookie, data)
        assert status == 200
        confirmed = _v2_http_confirmation(page)
        confirmed["ack_schema"] = "1"
        status, _, result = _request(
            server,
            "POST",
            "/admin/playlists/import/v3/linked/apply",
            cookie=cookie,
            form=confirmed,
        )
        assert status == 200, result
        assert b"ZIP v3 offline import complete" in result
        assert open_managed_state_store(root).load_readonly().schema_version == 11
        assert not client.calls


@pytest.mark.parametrize("old_overlay", [False, True])
def test_v3_linked_ordering_round_trip_preserves_owner_closure(tmp_path, old_overlay):
    data, historical = _donor(tmp_path, different_cover=True, ordering=True)
    parsed = inspect_playlist_bundle_v3(data)
    assert parsed.playlist["ordering"] == "latest_per_source_first"
    assert parsed.playlist["ordering_override"] == "latest_per_source_first"
    assert parsed.template is not None
    assert parsed.template.ordering is OrderingPolicy.EDITION_AT_DESC

    root, store, importer = _receiver(tmp_path, old_overlay=old_overlay)
    plan = importer.preview_linked(data)
    assert not plan.blocked
    baseline = (root / V11_OPERATIONAL_FILENAME).read_bytes()
    if old_overlay:
        with pytest.raises(PlaylistImportError, match="schema v11"):
            importer.apply_linked(data, plan.sources.fingerprint)
        assert (root / V11_OPERATIONAL_FILENAME).read_bytes() == baseline
    result = importer.apply_linked(data, plan.sources.fingerprint, confirm_schema=old_overlay)
    draft = store.load_readonly().templates[0]
    assert draft.ordering_override is OrderingPolicy.LATEST_PER_SOURCE_FIRST
    assert store.load_readonly().playlists == ()
    exporter = PlaylistExportService(
        store, ConfigurationSynchronization(), PortableCoverLoader(root)
    )
    outgoing = exporter.export("draft", result.current_draft_id, version=3)[1]
    restored = inspect_playlist_bundle_v3(outgoing)
    assert restored.playlist["ordering_override"] == parsed.playlist["ordering_override"]
    assert restored.template is not None
    assert len(restored.template.default_source_ids) == len(historical.default_source_ids)
    assert len(restored.template.duration_policy.exceptions) == 2
    assert restored.jpeg == parsed.jpeg
    assert restored.template_jpeg == parsed.template_jpeg
    assert restored.template_attribution == parsed.template_attribution


@pytest.mark.parametrize("ordering", [None, *OrderingPolicy])
@pytest.mark.parametrize("old_overlay", [False, True])
def test_v3_standalone_draft_round_trip_without_synthetic_owner_template(
    tmp_path, ordering, old_overlay
):
    draft = _draft(portable_id=UUID, ordering_override=ordering)
    donor = _service(
        tmp_path / "donor",
        ManagedState(schema_version=PLAYLIST_ORDERING_SCHEMA_VERSION, templates=(draft,)),
    )
    data = donor.export("draft", str(draft.id), version=3)[1]
    parsed = inspect_playlist_bundle_v3(data)
    assert parsed.template is None
    assert parsed.playlist["ordering_override"] == (ordering.value if ordering else None)
    root, store, importer = _receiver(tmp_path, old_overlay=old_overlay)
    plan = importer.preview(data)
    assert plan.status == "create"
    baseline = (root / V11_OPERATIONAL_FILENAME).read_bytes()
    if old_overlay:
        with pytest.raises(PlaylistImportError, match="schema v11"):
            importer.apply(
                data,
                plan.sources.fingerprint,
                keep_local=frozenset(),
                confirm_schema=False,
            )
        assert (root / V11_OPERATIONAL_FILENAME).read_bytes() == baseline
    result = importer.apply(
        data,
        plan.sources.fingerprint,
        keep_local=frozenset(),
        confirm_schema=old_overlay,
    )
    assert result.created_draft
    assert store.catalog.playlists == ()
    assert store.load_readonly().playlists == ()
    restored = store.load_readonly().templates[0]
    assert restored.owner_template_id is None
    assert restored.ordering_override is ordering
    exporter = PlaylistExportService(
        store, ConfigurationSynchronization(), PortableCoverLoader(root)
    )
    outgoing = exporter.export("draft", result.local_id, version=3)[1]
    again = inspect_playlist_bundle_v3(outgoing)
    assert again.template is None
    assert again.playlist["ordering_override"] == parsed.playlist["ordering_override"]
    assert again.playlist["portable_id"] == UUID
    assert again.jpeg == parsed.jpeg
    # A genuinely standalone duplicate remains an idempotent no-op.
    baseline = (root / V11_OPERATIONAL_FILENAME).read_bytes()
    duplicate = importer.preview(outgoing)
    assert duplicate.status == "identical"
    repeated = importer.apply(
        outgoing,
        duplicate.sources.fingerprint,
        keep_local=frozenset(),
        confirm_schema=False,
    )
    assert repeated.local_id == result.local_id
    assert not repeated.created_draft
    assert (root / V11_OPERATIONAL_FILENAME).read_bytes() == baseline


def test_v3_standalone_uuid_cannot_match_existing_linked_draft(tmp_path):
    data, _ = _donor(tmp_path, different_cover=True, ordering=True)
    root, store, importer = _receiver(tmp_path)
    plan = importer.preview_linked(data)
    importer.apply_linked(data, plan.sources.fingerprint, confirm_schema=True)
    state = store.load_readonly()
    linked = state.templates[0]
    assert linked.owner_template_id is not None
    covers = PortableCoverLoader(root)
    exporter = PlaylistExportService(store, ConfigurationSynchronization(), covers)
    original = exporter.export("draft", str(linked.id), version=3)[1]
    baseline = (root / V11_OPERATIONAL_FILENAME).read_bytes()

    # Construct a separate synthetic snapshot with identical current fields and
    # artwork but no owner link. The production exporter creates a valid v3 ZIP;
    # do not change the receiver's actual authority to manufacture the conflict.
    detached = replace(linked, owner_template_id=None)
    _, incoming = playlist_bundle(
        replace(state, templates=(detached,)), store, "draft", str(detached.id), covers, version=3
    )
    parsed = inspect_playlist_bundle_v3(incoming)
    assert parsed.template is None
    original_bundle = inspect_playlist_bundle_v3(original)
    assert original_bundle.template is not None
    assert parsed.playlist == original_bundle.playlist
    assert parsed.jpeg == original_bundle.jpeg

    conflict = importer.preview(incoming)
    assert conflict.status == "uuid_conflict"
    assert conflict.blocked
    assert "linked owner-template draft" in conflict.reason
    with pytest.raises(PlaylistImportError, match="linked owner-template draft"):
        importer.apply(
            incoming,
            conflict.sources.fingerprint,
            keep_local=frozenset(),
            confirm_schema=True,
        )
    assert (root / V11_OPERATIONAL_FILENAME).read_bytes() == baseline
    assert store.load_readonly() == state
    assert exporter.export("draft", str(linked.id), version=3)[1] == original


@pytest.mark.parametrize("override", ["future_policy", False, None])
def test_v3_rejects_unknown_or_inconsistent_ordering(tmp_path, override):
    data, _ = _donor(tmp_path, ordering=True)

    def edit(manifest, _files):
        manifest["playlist"]["ordering_override"] = override

    with pytest.raises(PlaylistBundleError):
        inspect_playlist_bundle_v3(rewrite(data, edit))


@pytest.mark.parametrize("linked", [False, True])
@pytest.mark.parametrize("old_overlay", [False, True])
def test_v3_admin_preview_apply_and_download(tmp_path, linked, old_overlay, monkeypatch):
    if linked:
        document, _ = _donor(tmp_path, ordering=True)
    else:
        draft = _draft(portable_id=UUID, ordering_override=OrderingPolicy.LATEST_PER_SOURCE_FIRST)
        donor = _service(
            tmp_path / "donor",
            ManagedState(schema_version=PLAYLIST_ORDERING_SCHEMA_VERSION, templates=(draft,)),
        )
        document = donor.export("draft", str(draft.id), version=3)[1]
    root, store, _importer = _receiver(tmp_path, old_overlay=old_overlay)
    decoded = []
    original_inspect = bundle_codec._inspect

    def counted_inspect(payload):
        decoded.append(payload)
        return original_inspect(payload)

    monkeypatch.setattr(bundle_codec, "_inspect", counted_inspect)
    with _server(root) as (server, client, _legacy):
        handler = server.RequestHandlerClass
        managed = handler.managed_admin_service
        source = handler.source_admin_service
        assert managed is not None and source is not None
        managed.store = source.store = store
        managed.catalog = source.catalog = store.catalog
        cookie = _login(server)
        before = (root / V11_OPERATIONAL_FILENAME).read_bytes()
        status, preview = _v2_http_preview(server, cookie, document, version=3)
        assert status == 200, preview
        assert decoded == [document]
        assert_valid_admin_html(preview.decode())
        assert b"latest_per_source_first" in preview
        assert (b'name="ack_schema"' in preview) == old_overlay
        action = (
            "/admin/playlists/import/v3/linked/apply"
            if linked
            else "/admin/playlists/import/v3/apply"
        )
        assert action.encode() in preview
        assert (root / V11_OPERATIONAL_FILENAME).read_bytes() == before
        if old_overlay:
            status, _, body = _request(
                server, "POST", action, cookie=cookie, form=_v2_http_confirmation(preview)
            )
            assert status == 409, body
            assert decoded == [document, document]
            assert (root / V11_OPERATIONAL_FILENAME).read_bytes() == before
            status, preview = _v2_http_preview(server, cookie, document, version=3)
            assert status == 200, preview
            assert decoded == [document, document, document]
        form = _v2_http_confirmation(preview)
        if old_overlay:
            form["ack_schema"] = "1"
        status, _, body = _request(server, "POST", action, cookie=cookie, form=form)
        assert status == 200, body
        assert decoded == [document] * (4 if old_overlay else 2)
        restored = store.load_readonly().templates[0]
        assert restored.ordering_override is OrderingPolicy.LATEST_PER_SOURCE_FIRST
        assert not store.load_readonly().playlists
        status, _, outgoing = _request(
            server,
            "GET",
            f"/admin/playlists/export.zip?kind=draft&id={restored.id}&version=3",
            cookie=cookie,
        )
        assert status == 200, outgoing
        parsed = inspect_playlist_bundle_v3(outgoing)
        assert parsed.playlist["ordering_override"] == "latest_per_source_first"
        assert (parsed.template is not None) == linked
        assert not client.calls


def test_linked_import_rejects_legacy_v2_before_state_access(tmp_path, monkeypatch):
    data, _ = _donor(tmp_path, version=2)
    root, store, importer = _receiver(tmp_path)
    before = (root / V11_OPERATIONAL_FILENAME).read_bytes()

    def forbidden(*_args, **_kwargs):
        pytest.fail("Legacy ZIP reached state access")

    monkeypatch.setattr(store, "load_readonly", forbidden)
    with pytest.raises(PlaylistBundleError):
        importer.preview_linked(data)
    with pytest.raises(PlaylistBundleError):
        importer.apply_linked(data, "unused")
    assert (root / V11_OPERATIONAL_FILENAME).read_bytes() == before
    assert not (root / "custom-covers").exists()


@pytest.mark.parametrize("linked", [False, True])
def test_spanish_v3_preview_preserves_confirmation_and_blocking(tmp_path, linked):
    from news_bulletin_playlist.playlist_import_web import preview_linked_page, preview_page
    from news_bulletin_playlist.web_locale import web_locale

    if linked:
        document, _ = _donor(tmp_path)
    else:
        draft = _draft(portable_id=UUID)
        donor = _service(
            tmp_path / "donor",
            ManagedState(schema_version=PLAYLIST_ORDERING_SCHEMA_VERSION, templates=(draft,)),
        )
        document = donor.export("draft", str(draft.id), version=3)[1]
    root, _, importer = _receiver(tmp_path, old_overlay=True)
    before = (root / V11_OPERATIONAL_FILENAME).read_bytes()
    with web_locale("es"):
        if linked:
            plan = importer.preview_linked(document)
            page = preview_linked_page(plan, "preview", "csrf").decode()
            blocked_plan = replace(
                plan,
                blocked=True,
                reason="Portable identity already exists; do not overwrite a restored playlist",
            )
            blocked = preview_linked_page(blocked_plan, "preview", "csrf").decode()
            assert "No se creará ni vinculará ningún destino de Spotify." in page
            assert "Diferencias" in page
            assert "bloquean toda la importación" in page
            assert "Configuración exacta de la lista entrante" in page
            assert "Todo listo para confirmar la instalación sin conexión" in page
            assert "La identidad portable ya existe" in blocked
            assert plan.reason not in page
            assert 'action="/admin/playlists/import/v3/linked/apply"' in page
        else:
            preview = importer.preview(document)
            page = preview_page(preview, "preview", "csrf").decode()
            blocked_preview = replace(
                preview,
                status="uuid_conflict",
                reason="UUID exists with different effective configuration or artwork",
            )
            blocked = preview_page(blocked_preview, "preview", "csrf").decode()
            assert "crear una NUEVA lista en Spotify" in page
            assert "Emisora importada" in page
            assert "Comparación" in page
            assert "Conservar configuración local." in page
            assert "Keep local configuration" not in page
            assert "Crear un borrador local editable" in page
            assert "El UUID ya existe con una configuración efectiva o portada diferente" in blocked
            assert "uuid_conflict" in blocked
            assert preview.reason not in page
            assert 'action="/admin/playlists/import/v3/apply"' in page
    assert_valid_admin_html(page)
    assert_valid_admin_html(blocked)
    assert 'name="ack_schema" value="1" required' in page
    assert 'name="confirm" value="1" required' in page
    assert 'name="preview_id" value="preview"' in page
    assert 'name="csrf_token" value="csrf"' in page
    assert 'name="confirm" value="1" required' not in blocked
    assert 'value="apply"' not in blocked
    assert "Cancelar importación" in blocked
    assert (root / V11_OPERATIONAL_FILENAME).read_bytes() == before
