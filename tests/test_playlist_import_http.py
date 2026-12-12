from __future__ import annotations

import http.client
import json
import re

import pytest
from _admin_effect_guards import forbid_effects as _forbid_effects
from _admin_http import csrf as _csrf
from _admin_http import login as _login
from _admin_http import request as _request
from _file_snapshots import snapshot_files as _files
from _html import assert_valid_admin_html
from _multipart import import_upload as _multipart
from _playlist_template_fixtures import _draft
from _portable_playlist_fixtures import UUID, donor, rewrite
from _source_admin_http_fixtures import _server

from news_bulletin_playlist import playlist_import
from news_bulletin_playlist.managed_state import ManagedState, ManagedStateStore
from news_bulletin_playlist.playlist_import_web import imported_draft_editor
from news_bulletin_playlist.portable_playlists import (
    MAX_PLAYLIST_ZIP_BYTES,
    canonical_json,
)
from news_bulletin_playlist.v11_managed_adapter import open_managed_state_store
from news_bulletin_playlist.v11_operational_storage import V11OperationalStore

ROOT = "/admin/playlists/import"
V3 = ROOT + "/v3"


def _standalone(tmp_path):
    return donor(tmp_path, draft=_draft(portable_id=UUID), version=3)


def post(server, cookie, document, token, headers=None, *, path=V3 + "/preview"):
    kind, body = _multipart(token, document, media_type="application/zip")
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    extra = {"Content-Type": kind} | ({"Cookie": cookie} if cookie else {}) | (headers or {})
    connection.request("POST", path, body=body, headers=extra)
    response = connection.getresponse()
    result = response.status, dict(response.getheaders()), response.read()
    connection.close()
    return result


def test_zip_upload_fixture_preserves_document_bytes() -> None:
    marker = b"Content-Type: application/json"
    payload = b"before" + marker + b"after"
    kind, body = _multipart("csrf", payload, media_type="application/zip")
    assert kind == "multipart/form-data; boundary=source-import-test-boundary"
    assert body.count(b"Content-Type: application/zip") == 1
    assert body.endswith(payload + b"\r\n--source-import-test-boundary--\r\n")


def form(page):
    match = re.search(rb'name="preview_id" value="([A-Za-z0-9_-]+)"', page)
    assert match
    return {
        "csrf_token": _csrf(page),
        "preview_id": match[1].decode(),
        "action": "apply",
        "confirm": "1",
        "ack_schema": "1",
    }


def preview(server, cookie, document):
    page = _request(server, "GET", ROOT, cookie=cookie)[2]
    status, _, page = post(server, cookie, document, _csrf(page))
    assert status == 200, page
    return page


@pytest.mark.parametrize(
    "path", [ROOT, V3 + "/preview", V3 + "/apply", "/admin/playlists/imported/update"]
)
def test_authentication(tmp_path, path):
    with _server(tmp_path) as (server, _, store):
        original = _files(tmp_path)
        assert _request(server, "GET" if path == ROOT else "POST", path)[0] in {303, 401, 403}
        assert _files(tmp_path) == original


def test_preview_is_readonly_and_apply_is_single_offline_commit(tmp_path, monkeypatch):
    document = _standalone(tmp_path)
    with _server(tmp_path) as (server, client, store):
        store.save(ManagedState())
        cookie = _login(server)
        _request(server, "GET", "/admin/sources/new", cookie=cookie)
        before = _files(tmp_path)
        original_save = ManagedStateStore.save
        _forbid_effects(monkeypatch, server.RequestHandlerClass.source_admin_service, server)
        page = preview(server, cookie, document)
        assert_valid_admin_html(page.decode())
        assert b"schema v11" not in page or b"v9" in page
        assert _files(tmp_path) == before and not client.calls
        saved = []

        def save(self, state):
            saved.append(state)
            return original_save(self, state)

        monkeypatch.setattr(ManagedStateStore, "save", save)
        status, headers, page = _request(
            server, "POST", V3 + "/apply", cookie=cookie, form=form(page)
        )
        assert status == 200, page
        assert headers["Cache-Control"] == "no-store"
        assert len(saved) == 1 and saved[0].schema_version == 11
        assert_valid_admin_html(page.decode())
        assert not client.calls
        after = _files(tmp_path)
        page = preview(server, cookie, document)
        assert b"identical" in page
        assert _request(server, "POST", V3 + "/apply", cookie=cookie, form=form(page))[0] == 200
        assert len(saved) == 1 and _files(tmp_path) == after


@pytest.mark.parametrize(
    "change",
    [
        {"csrf_token": "wrong"},
        {"confirm": "0"},
        {"ack_schema": "0"},
        {"preview_id": "wrong"},
        {"decision_99": "keep_local"},
        {"document": "tampered"},
        {"confirm": ["1", "1"]},
    ],
)
def test_manipulated_apply_no_writes(tmp_path, change):
    document = _standalone(tmp_path)
    with _server(tmp_path) as (server, _, store):
        store.save(ManagedState())
        cookie = _login(server)
        page = preview(server, cookie, document)
        before = _files(tmp_path)
        assert _request(server, "POST", V3 + "/apply", cookie=cookie, form=form(page) | change)[
            0
        ] in {400, 403, 409}
        assert _files(tmp_path) == before


def test_sessions_stale_replay_and_cancel(tmp_path):
    document = _standalone(tmp_path)
    with _server(tmp_path) as (server, _, store):
        store.save(ManagedState())
        a = _login(server)
        b = _login(server)
        page = preview(server, a, document)
        assert _request(server, "POST", V3 + "/apply", cookie=b, form=form(page))[0] == 403
        other = preview(server, b, document)
        assert (
            _request(
                server,
                "POST",
                V3 + "/apply",
                cookie=b,
                form=form(other) | {"preview_id": form(page)["preview_id"]},
            )[0]
            == 409
        )
        store.save(ManagedState(schema_version=7))
        before = _files(tmp_path)
        assert _request(server, "POST", V3 + "/apply", cookie=a, form=form(page))[0] == 409
        assert _files(tmp_path) == before
        page = preview(server, a, document)
        values = form(page) | {"action": "cancel"}
        assert _request(server, "POST", V3 + "/apply", cookie=a, form=values)[0] == 200
        assert _request(server, "POST", V3 + "/apply", cookie=a, form=values)[0] == 403
        assert _files(tmp_path) == before


def test_unsupported_capabilities_shown_but_apply_blocked(tmp_path):
    def edit(m, d):
        data = json.loads(d["sources.json"])
        data["sources"][0]["processing"]["parser"]["id"] = "unknown"
        raw = canonical_json(data)
        d["sources.json"] = raw
        import hashlib

        m["files"]["sources.json"] = {"size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}

    document = rewrite(_standalone(tmp_path), edit)
    with _server(tmp_path) as (server, _, store):
        store.save(ManagedState())
        cookie = _login(server)
        before = _files(tmp_path)
        page = preview(server, cookie, document)
        assert b"unsupported" in page and b"Apply import" not in page
        assert_valid_admin_html(page.decode())
        assert _request(server, "POST", V3 + "/apply", cookie=cookie, form=form(page))[0] == 422
        assert _files(tmp_path) == before


def test_xss_and_oversized_upload(tmp_path):
    document = rewrite(
        _standalone(tmp_path),
        lambda m, d: m["playlist"].update(display_name='<img src=x onerror="alert(1)">'),
    )
    with _server(tmp_path) as (server, _, store):
        store.save(ManagedState())
        cookie = _login(server)
        page = preview(server, cookie, document)
        assert b"<img src=x" not in page and b"&lt;img" in page
        token = _csrf(_request(server, "GET", ROOT, cookie=cookie)[2])
        before = _files(tmp_path)
        assert (
            post(
                server,
                cookie,
                document,
                token,
                {"Content-Length": str(MAX_PLAYLIST_ZIP_BYTES + 8193)},
            )[0]
            == 413
        )
        assert _files(tmp_path) == before


def test_imported_editor_exact_seconds_exception_fields_and_no_oauth_activation(
    tmp_path, monkeypatch
):
    document = _standalone(tmp_path)
    with _server(tmp_path) as (server, _, store):
        store.save(ManagedState())
        cookie = _login(server)
        page = preview(server, cookie, document)
        assert _request(server, "POST", V3 + "/apply", cookie=cookie, form=form(page))[0] == 200
        draft = store.load_readonly().templates[0]
        csrf = _csrf(_request(server, "GET", ROOT, cookie=cookie)[2])
        editor = imported_draft_editor(draft, csrf)
        assert_valid_admin_html(
            '<!doctype html><html lang="en"><head><title>Edit</title>'
            '<meta name="viewport" content="width=device-width, initial-scale=1"></head>'
            "<body><h1>Edit</h1>" + editor + "</body></html>"
        )
        fields = {
            name: value
            for name, value in re.findall(
                r'<input type="hidden" name="([^"]+)" value="([^"]*)">', editor
            )
        }
        fields |= {
            "display_name": "Edited",
            "description": "D" * 10000,
            "source_ids": "\n".join(draft.default_source_ids),
            "countries": ",".join(draft.countries),
            "languages": ",".join(draft.languages),
            "retention_hours": "9000",
            "max_episodes": "12000",
            "min_seconds": "121",
            "max_seconds": "100001",
            "exceptions": "[]",
            "cover_id": draft.cover_id,
        }
        status, _, body = _request(
            server, "POST", "/admin/playlists/imported/update", cookie=cookie, form=fields
        )
        assert status == 200, body
        updated = store.load_readonly().templates[0]
        assert (
            updated.min_duration_seconds == 121
            and updated.max_duration_seconds == 100001
            and updated.portable_id == draft.portable_id
        )
        assert updated.portable_metadata == draft.portable_metadata

        def forbidden(*a, **kw):
            pytest.fail("Activation fetched OAuth for imported draft")

        class Auth:
            get_access_token = forbidden

        monkeypatch.setattr(server.RequestHandlerClass, "managed_admin_auth", Auth())
        csrf = _csrf(_request(server, "GET", ROOT, cookie=cookie)[2])
        assert _request(
            server,
            "POST",
            "/admin/playlists/activate",
            cookie=cookie,
            form={"csrf_token": csrf, "template_id": str(draft.id)},
        )[0] in {400, 409}


def test_preview_expiry_capacity_and_document_kind_binding(tmp_path):
    from datetime import UTC, datetime, timedelta

    from news_bulletin_playlist.admin_session import AdminSessionManager, SourceImportCapacityError
    from news_bulletin_playlist.catalog import BUILTIN_CATALOG
    from news_bulletin_playlist.portable_sources import export_sources

    manager = AdminSessionManager()
    now = datetime.now(UTC)
    document = _standalone(tmp_path)
    ids = []
    for _ in range(8):
        session = manager.create_session(now=now)
        ids.append(session)
        manager.stage_source_import(session, document, "fingerprint", now=now, kind="playlist-v3")
    session = manager.create_session(now=now)
    with pytest.raises(SourceImportCapacityError):
        manager.stage_source_import(session, document, "fp", now=now, kind="playlist-v3")
    context = manager.stage_source_import(ids[0], document, "fp", now=now, kind="playlist-v3")
    assert manager.take_source_import(ids[0], context.preview_id, now=now) is None
    assert (
        manager.take_source_import(
            ids[0], context.preview_id, now=now + timedelta(minutes=11), kind="playlist-v3"
        )
        is None
    )
    source = manager.stage_source_import(
        ids[0], export_sources((BUILTIN_CATALOG.sources[0],)), "fp", now=now
    )
    assert (
        manager.take_source_import(ids[0], source.preview_id, now=now, kind="playlist-v3") is None
    )
    assert manager.take_source_import(ids[0], source.preview_id, now=now) == source

    # Retain the 2 MiB v3 session bound and reject retired kinds.
    v3_document = b"x" * (1024 * 1024 + 1)
    v3_context = manager.stage_source_import(ids[0], v3_document, "fp", now=now, kind="playlist-v3")
    for retired in ("playlist", "playlist-v2"):
        assert (
            manager.take_source_import(ids[0], v3_context.preview_id, now=now, kind=retired) is None
        )
        with pytest.raises(ValueError, match="size"):
            manager.stage_source_import(ids[0], document, "fp", now=now, kind=retired)
    assert (
        manager.take_source_import(ids[0], v3_context.preview_id, now=now, kind="playlist-v3")
        == v3_context
    )
    with pytest.raises(ValueError, match="size"):
        manager.stage_source_import(
            ids[0],
            b"x" * (MAX_PLAYLIST_ZIP_BYTES + 1),
            "fp",
            now=now,
            kind="playlist-v3",
        )


def test_expanded_form_reader_rejects_truncated_body():
    import io
    from types import SimpleNamespace

    from news_bulletin_playlist.runtime import HealthHandler

    request = SimpleNamespace(
        headers={"Content-Type": "application/x-www-form-urlencoded", "Content-Length": "20"},
        rfile=io.BytesIO(b"x=y"),
    )
    with pytest.raises(ValueError, match="Incomplete"):
        HealthHandler._read_form(request, max_bytes=100)


def test_import_and_edit_page_work_without_oauth_services(tmp_path, monkeypatch):
    document = _standalone(tmp_path)
    with _server(tmp_path) as (server, _, store):
        store.save(ManagedState())
        V11OperationalStore(tmp_path).initialize_from_legacy()
        owner = open_managed_state_store(tmp_path)
        cookie = _login(server)
        _request(server, "GET", ROOT, cookie=cookie)
        source_service = server.RequestHandlerClass.source_admin_service
        real_save = ManagedStateStore.save
        _forbid_effects(monkeypatch, source_service, server)
        monkeypatch.setattr(ManagedStateStore, "save", real_save)
        monkeypatch.setattr(server.RequestHandlerClass, "managed_admin_service", None)
        monkeypatch.setattr(server.RequestHandlerClass, "source_admin_service", None)
        retired_reads = []
        read_retired = playlist_import.retired_source_ids

        def count_retired(store):
            result = read_retired(store)
            retired_reads.append(result)
            return result

        monkeypatch.setattr(playlist_import, "retired_source_ids", count_retired)
        page = preview(server, cookie, document)
        assert retired_reads == [frozenset()]
        retired_reads.clear()
        assert _request(server, "POST", V3 + "/apply", cookie=cookie, form=form(page))[0] == 200
        # Apply keeps its independent early stale check and full preview validation.
        assert retired_reads == [frozenset(), frozenset()]
        draft = owner.load_readonly().templates[0]
        before = _files(tmp_path)
        status, headers, page = _request(
            server, "GET", "/admin/playlists/imported/edit?id=" + str(draft.id), cookie=cookie
        )
        assert status == 200
        assert headers["Cache-Control"] == "no-store"
        assert_valid_admin_html(page.decode())
        assert _files(tmp_path) == before
        server.RequestHandlerClass.inspection_hold = True
        try:
            status, _, held_page = _request(
                server,
                "GET",
                "/admin/playlists/imported/edit?id=" + str(draft.id),
                cookie=cookie,
            )
            assert status == 200
            assert b"Startup inspection hold is active" in held_page
            assert b"Imported draft edits and Spotify writes are locked" in held_page
            assert _files(tmp_path) == before
        finally:
            server.RequestHandlerClass.inspection_hold = False


@pytest.mark.parametrize(
    "description",
    ["\nFirst\nSecond", "\r\nFirst\r\nSecond\r", "Mixed\rline\nnext\r\nlast", "x" * 65534 + "\nx"],
)
def test_browser_textarea_roundtrip_preserves_original_text(tmp_path, description):
    import hashlib
    from html.parser import HTMLParser
    from types import SimpleNamespace

    from _playlist_template_fixtures import _draft
    from _portable_playlist_fixtures import UUID

    from news_bulletin_playlist.diagnostics_runtime import DiagnosticOperationalHealthHandler
    from news_bulletin_playlist.engine_runtime import ConfigurationSynchronization
    from news_bulletin_playlist.managed_provisioning import ProvisioningJournal
    from news_bulletin_playlist.source_import import SourceImportService

    metadata = canonical_json(
        {
            "original_id": "foreign",
            "kind": "draft",
            "configuration": {"enabled": None, "hidden": False},
            "cover_id": "custom_default",
            "cover_origin": "bundled",
            "cover_sha256": "0" * 64,
            "attribution": {
                "credit": None,
                "license": None,
                "provenance": "test",
                "reference": None,
            },
        }
    ).decode()
    draft = _draft(
        portable_id=UUID,
        portable_metadata=metadata,
        cover_id="custom_default",
        description=description,
        display_name="News\r\nAcross",
    )

    class MemoryStore(ManagedStateStore):
        state = ManagedState(schema_version=10, templates=(draft,))

        def load_readonly(self):
            return self.state

        def load(self):
            return self.state

        def save(self, state):
            self.state = state

    store = MemoryStore(tmp_path / "unused.json")

    class Textareas(HTMLParser):
        def __init__(self):
            super().__init__()
            self.active = None
            self.values = {}

        def handle_starttag(self, tag, attrs):
            if tag == "textarea":
                self.active = dict(attrs).get("name")
                self.values[self.active] = ""

        def handle_data(self, data):
            if self.active:
                self.values[self.active] += data

        def handle_endtag(self, tag):
            if tag == "textarea":
                self.active = None

    from news_bulletin_playlist.web_locale import web_locale

    with web_locale("es"):
        body = imported_draft_editor(draft, "csrf")
    assert "IDs de emisoras en orden" in body
    assert "JSON estricto" in body
    assert "Se conservan los segundos exactos" in body
    assert "Guardar borrador importado" in body
    assert '<label><span lang="es">Nombre</span>\n<textarea name="display_name"' in body
    assert '<label><span lang="es">Descripción</span>\n<textarea\nname="description"' in body
    assert 'action="/admin/playlists/imported/update"' in body
    assert 'name="csrf_token" value="csrf"' in body
    parser = Textareas()
    parser.feed(body)
    submitted = {}
    for field in ("display_name", "description"):
        # HTML parsing normalizes CR/LF, then removes one immediate leading LF in textarea.
        value = parser.values[field].replace("\r\n", "\n").replace("\r", "\n")
        if value.startswith("\n"):
            value = value[1:]
        original = getattr(draft, field)
        assert value == original.replace("\r\n", "\n").replace("\r", "\n")
        submitted[field] = value.replace("\n", "\r\n")  # Browser form serialization.
    form = {
        k: [v]
        for k, v in {
            "csrf_token": "csrf",
            "template_id": str(draft.id),
            "fingerprint": hashlib.sha256(repr(draft).encode()).hexdigest(),
            **submitted,
            "source_ids": "\r\n".join(draft.default_source_ids),
            "countries": ",".join(draft.countries),
            "languages": ",".join(draft.languages),
            "retention_hours": str(draft.retention_hours),
            "max_episodes": str(draft.max_episodes),
            "min_seconds": str(draft.min_duration_seconds),
            "max_seconds": str(draft.max_duration_seconds),
            "exceptions": "[]",
            "cover_id": draft.cover_id,
        }.items()
    }
    service = SourceImportService(
        store, ConfigurationSynchronization(), ProvisioningJournal(tmp_path / "absent.json")
    )
    DiagnosticOperationalHealthHandler._update_imported_draft(
        SimpleNamespace(data_dir=tmp_path), service, form
    )
    stored = store.load_readonly().templates[0]
    assert stored.description == draft.description and stored.display_name == draft.display_name


def test_v3_upload_limit_is_2_mib(tmp_path):
    with _server(tmp_path) as (server, client, store):
        cookie = _login(server)
        original = _files(tmp_path)
        document = b"x" * (1024 * 1024 + 1)
        upload = _request(server, "GET", ROOT, cookie=cookie)[2]
        status, _, _ = post(server, cookie, document, _csrf(upload))
        assert status == 400
        assert _files(tmp_path) == original and not client.calls

        upload = _request(server, "GET", ROOT, cookie=cookie)[2]
        oversized = b"x" * (MAX_PLAYLIST_ZIP_BYTES + 1)
        status, _, _ = post(server, cookie, oversized, _csrf(upload))
        assert status == 413
        assert _files(tmp_path) == original and not client.calls


@pytest.mark.parametrize("version", ["", "/v2"])
@pytest.mark.parametrize("action", ["preview", "apply"])
def test_retired_import_routes_fail_closed(tmp_path, version, action):
    path = ROOT + version + "/" + action
    with _server(tmp_path) as (server, client, store):
        cookie = _login(server)
        before = _files(tmp_path)
        assert _request(server, "POST", path)[0] in {303, 401, 403}
        status, _, body = _request(server, "POST", path, cookie=cookie)
        assert status == 410 and b"ZIP v3" in body
        assert _files(tmp_path) == before and not client.calls
        server.RequestHandlerClass.inspection_hold = True
        try:
            assert _request(server, "POST", path, cookie=cookie)[0] == 423
        finally:
            server.RequestHandlerClass.inspection_hold = False


@pytest.mark.parametrize("version", [1, 2])
def test_old_archives_rejected_by_v3_preview(tmp_path, version):
    document = donor(tmp_path, version=version)
    with _server(tmp_path) as (server, client, store):
        cookie = _login(server)
        before = _files(tmp_path)
        token = _csrf(_request(server, "GET", ROOT, cookie=cookie)[2])
        status, _, body = post(server, cookie, document, token)
        assert status == 400 and b"Only playlist ZIP v3 is supported" in body
        assert _files(tmp_path) == before and not client.calls


@pytest.mark.parametrize("linked", [False, True])
def test_spanish_zip_result_preserves_outcome_and_warning(linked: bool) -> None:
    from news_bulletin_playlist.playlist_import import (
        LinkedPlaylistImportResult,
        PlaylistImportResult,
    )
    from news_bulletin_playlist.playlist_import_web import result_linked_page, result_page
    from news_bulletin_playlist.web_locale import web_locale

    with web_locale("es"):
        if linked:
            cancelled = result_linked_page(None).decode()
            result = LinkedPlaylistImportResult("owner", "<draft>", 2)
            normal = result_linked_page(result).decode()
            recovered = result_linked_page(
                LinkedPlaylistImportResult("owner", "<draft>", 2, recovered=True)
            ).decode()
            assert "Importación ZIP v3 sin conexión completada" in normal
            assert "No se ha contactado con Spotify" in normal
            assert "Plantilla del propietario" in normal
            assert "No se ha reintentado a ciegas" in recovered
        else:
            cancelled = result_page(None).decode()
            normal = result_page(PlaylistImportResult("<draft>", 2, True)).decode()
            recovered = result_page(
                PlaylistImportResult("<draft>", 2, True, recovered=True)
            ).decode()
            reused = result_page(PlaylistImportResult("<draft>", 0, False)).decode()
            assert "Se ha creado el borrador local" in normal
            assert "No se ha escrito configuración ni portada." in reused
            assert "No se ha reintentado." in recovered
            assert_valid_admin_html(reused)
    for page in (cancelled, normal, recovered):
        assert_valid_admin_html(page)
        assert "Volver a las listas" in page
    assert "No se ha instalado ninguna configuración." in cancelled
    assert "Editar borrador local" not in cancelled
    assert "Editar borrador local" in normal
    assert "Comprueba el estado del almacenamiento." in recovered
    assert "Comprueba el estado del almacenamiento." not in normal
    assert "&lt;draft&gt;" in normal and "<draft>" not in normal
