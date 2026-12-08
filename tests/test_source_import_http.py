"""Authenticated source upload, immutable preview and session-bound explicit apply."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
from _admin_effect_guards import forbid_effects as _forbid_effects
from _admin_http import csrf as _csrf
from _admin_http import login as _login
from _admin_http import request as _request
from _file_snapshots import snapshot_files as _files
from _html import assert_valid_admin_html
from _installed_fixtures import _rich_state
from _source_admin_http_fixtures import _server
from _source_import_fixtures import _mixed_document
from _source_import_http_fixtures import ROOT, _form, _post

from news_bulletin_playlist.catalog import BUILTIN_CATALOG
from news_bulletin_playlist.managed_provisioning import ProvisioningIntent, ProvisioningState
from news_bulletin_playlist.managed_state import ManagedState, ManagedStateStore
from news_bulletin_playlist.models import ExternalReference, SourceId
from news_bulletin_playlist.portable_sources import export_sources
from news_bulletin_playlist.v11_operational_storage import V11OperationalStore


def _document(**changes):
    source = replace(
        BUILTIN_CATALOG.sources[0],
        id=SourceId("foreign_source"),
        external_references=(ExternalReference("spotify", "show", "B" * 22),),
    )
    return export_sources((replace(source, **changes),))


@pytest.fixture
def installation(tmp_path):
    with _server(tmp_path) as (server, client, store):
        state = _rich_state()
        store.save(state)
        service = server.RequestHandlerClass.source_admin_service
        service.provisioning_journal.save(
            ProvisioningIntent(
                ProvisioningState.REQUEST_STARTED,
                BUILTIN_CATALOG.playlists[0].id,
                "Pending",
                "Keep description",
                "spain_spanish_news",
                (SourceId("ser"),),
                retention_hours=48,
                max_episodes=50,
                max_duration_seconds=900,
            )
        )
        (tmp_path / "oauth-sentinel.json").write_text('{"token":"private-token-sentinel"}')
        cookie = _login(server)
        status, _, page = _request(server, "GET", ROOT, cookie=cookie)
        assert status == 200
        yield server, cookie, store, service, client, state, page


def _guard(monkeypatch, service, server):
    save = ManagedStateStore.save
    _forbid_effects(monkeypatch, service, server)
    flags = {"allow_save": False, "saves": 0}

    def guarded(store, state):
        if not flags["allow_save"]:
            pytest.fail("Preview/no-op must not save")
        flags["saves"] += 1
        return save(store, state)

    monkeypatch.setattr(ManagedStateStore, "save", guarded)
    return flags


def test_sources_page_links_to_import_and_upload_form_is_private(installation):
    server, cookie, store, service, client, state, page = installation
    assert b'type="file"' in page and b'enctype="multipart/form-data"' in page
    assert_valid_admin_html(page.decode())
    status, headers, page = _request(server, "GET", ROOT, cookie=cookie)
    assert status == 200 and headers["Cache-Control"] == "no-store"
    assert b"Preview import" in page
    status, headers, spanish = _request(
        server, "GET", ROOT, cookie=f"{cookie}; news_playlist_language=es"
    )
    assert status == 200 and headers["Cache-Control"] == "no-store"
    assert b'<html lang="es">' in spanish
    assert b"Importar emisoras" in spanish
    assert "Previsualizar importación".encode() in spanish
    assert b"Nunca se sobrescriben las emisoras existentes." in spanish
    assert b"256 KiB y 100 emisoras" in spanish
    assert b'action="/admin/sources/import/preview"' in spanish
    assert b'enctype="multipart/form-data"' in spanish
    assert b'accept=".json,application/json" required' in spanish
    assert b'name="csrf_token"' in spanish
    assert_valid_admin_html(spanish.decode())
    _, _, page = _request(server, "GET", "/admin/sources", cookie=cookie)
    assert b'href="/admin/sources/import">Import sources</a>' in page


@pytest.mark.parametrize("language", ["en", "es"])
def test_preview_is_readonly_and_explicit_apply_preserves_all_other_files(
    installation, monkeypatch, language
):
    server, cookie, store, service, client, state, page = installation
    cookie += f"; news_playlist_language={language}"
    before = _files(store.path.parent)
    flags = _guard(monkeypatch, service, server)
    status, headers, body = _post(server, cookie, _document(), _csrf(page))
    assert status == 200
    assert headers["Cache-Control"] == "no-store"
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert b"create" in body
    if language == "es":
        assert b"No se ha instalado nada." in body
    else:
        assert b"Nothing has been installed" in body
    assert_valid_admin_html(body.decode())
    assert _files(store.path.parent) == before
    flags["allow_save"] = True
    status, _, result = _request(server, "POST", ROOT + "/apply", cookie=cookie, form=_form(body))
    assert status == 200
    if language == "es":
        assert b"Emisoras instaladas: 1." in result
        assert "Importación de emisoras completada".encode() in result
        assert b"ID original" in result and b"ID local" in result
    else:
        assert b"1 source(s) installed" in result
    assert b"foreign_source" in result
    assert_valid_admin_html(result.decode())
    assert flags["saves"] == 1
    loaded = store.load_readonly()
    assert replace(loaded, sources=state.sources) == state
    after = _files(store.path.parent)
    assert {name: data for name, data in after.items() if name != store.path.name} == {
        name: data for name, data in before.items() if name != store.path.name
    }
    assert client.calls == []
    # Replay is CSRF-rejected and cannot save a second time.
    assert _request(server, "POST", ROOT + "/apply", cookie=cookie, form=_form(body))[0] == 403
    assert flags["saves"] == 1
    # A fresh preview of the same document is a true no-op.
    _, _, page = _request(server, "GET", ROOT, cookie=cookie)
    status, _, body = _post(server, cookie, _document(), _csrf(page))
    assert status == 200 and b"reuse" in body
    flags["allow_save"] = False
    status, _, result = _request(server, "POST", ROOT + "/apply", cookie=cookie, form=_form(body))
    assert status == 200
    if language == "es":
        assert "No se ha escrito ninguna configuración.".encode() in result
    else:
        assert b"No configuration was written." in result
    assert _files(store.path.parent) == after


@pytest.mark.parametrize(
    "method,path", [("GET", ROOT), ("POST", ROOT + "/preview"), ("POST", ROOT + "/apply")]
)
def test_unauthenticated_import_never_reads_state(installation, monkeypatch, method, path):
    server, cookie, store, service, client, state, page = installation

    def forbidden(*args, **kwargs):
        pytest.fail("Unauthenticated import read state")

    monkeypatch.setattr(ManagedStateStore, "load_readonly", forbidden)
    if path.endswith("/preview"):
        status = _post(server, None, _document(), _csrf(page))[0]
    else:
        status = _request(
            server, method, path, form={"csrf_token": "bad"} if method == "POST" else None
        )[0]
    assert status == 303


@pytest.mark.parametrize("stage", ["preview", "apply"])
def test_csrf_is_required_before_import_state_access(installation, monkeypatch, stage):
    server, cookie, store, service, client, state, page = installation
    body = page
    if stage == "apply":
        status, _, body = _post(server, cookie, _document(), _csrf(page))
        assert status == 200
    before = _files(store.path.parent)
    _guard(monkeypatch, service, server)

    def forbidden(*args, **kwargs):
        pytest.fail("Invalid CSRF must not read configuration")

    monkeypatch.setattr(store, "load_readonly", forbidden)
    if stage == "preview":
        status = _post(server, cookie, _document(), "x" * 32)[0]
    else:
        form = _form(body)
        form["csrf_token"] = "x" * 32
        status = _request(server, "POST", ROOT + "/apply", cookie=cookie, form=form)[0]
    assert status == 403
    assert _files(store.path.parent) == before


def test_two_sessions_cannot_confirm_each_others_preview(installation, monkeypatch):
    server, cookie, store, service, client, state, page = installation
    second_cookie = _login(server)
    _, _, second_page = _request(server, "GET", ROOT, cookie=second_cookie)
    _guard(monkeypatch, service, server)
    status, _, body = _post(server, cookie, _document(), _csrf(page))
    assert status == 200
    form = _form(body)
    form["csrf_token"] = _csrf(second_page)
    assert _request(server, "POST", ROOT + "/apply", cookie=second_cookie, form=form)[0] == 409
    # The failed other-session request did not consume the rightful owner's context.
    form = _form(body)
    form["action"] = "cancel"
    assert _request(server, "POST", ROOT + "/apply", cookie=cookie, form=form)[0] == 200
    assert client.calls == []


def test_superseded_preview_cannot_confirm_a_new_document(installation, monkeypatch):
    server, cookie, store, service, client, state, page = installation
    _guard(monkeypatch, service, server)
    _, _, first = _post(server, cookie, _document(display_name="First"), _csrf(page))
    _, _, second = _post(server, cookie, _document(display_name="Second"), _csrf(first))
    form = _form(first)
    form["csrf_token"] = _csrf(second)
    assert _request(server, "POST", ROOT + "/apply", cookie=cookie, form=form)[0] == 409


@pytest.mark.parametrize("change", ["state", "pending"])
def test_stale_http_confirmation_requires_new_preview(installation, monkeypatch, change):
    server, cookie, store, service, client, state, page = installation
    status, _, body = _post(server, cookie, _document(), _csrf(page))
    assert status == 200
    if change == "state":
        store.save(replace(state, quarantined_templates=()))
    else:
        intent = service.provisioning_journal.load()
        service.provisioning_journal.save(replace(intent, display_name="Changed pending"))
    before = _files(store.path.parent)
    _guard(monkeypatch, service, server)
    assert _request(server, "POST", ROOT + "/apply", cookie=cookie, form=_form(body))[0] == 409
    assert _files(store.path.parent) == before


@pytest.mark.parametrize(
    "change", ["document", "unknown", "missing_confirm", "bad_decision", "duplicate_field"]
)
def test_tampered_confirmation_does_not_install(installation, monkeypatch, change):
    server, cookie, store, service, client, state, page = installation
    _guard(monkeypatch, service, server)
    status, _, body = _post(server, cookie, _document(), _csrf(page))
    assert status == 200
    before = _files(store.path.parent)
    form = _form(body)
    if change == "document":
        form["document"] = _document().decode()
    elif change == "unknown":
        form["replace_local"] = "1"
    elif change == "missing_confirm":
        form.pop("confirm")
    elif change == "bad_decision":
        form["decision_0"] = "keep_local"
    else:
        form["confirm"] = ["1", "1"]
    status = _request(server, "POST", ROOT + "/apply", cookie=cookie, form=form)[0]
    assert status in {400, 409}
    assert _files(store.path.parent) == before


@pytest.mark.parametrize("language", ["en", "es"])
def test_keep_local_conflict_and_cancel_are_explicit_no_ops(installation, monkeypatch, language):
    server, cookie, store, service, client, state, page = installation
    cookie += f"; news_playlist_language={language}"
    document = export_sources((replace(BUILTIN_CATALOG.sources[0], display_name="Foreign name"),))
    before = _files(store.path.parent)
    _guard(monkeypatch, service, server)
    status, _, body = _post(server, cookie, document, _csrf(page))
    assert status == 200
    assert b"conflict" in body and b"Foreign name" in body and b"Cadena SER" in body
    assert_valid_admin_html(body.decode())
    keep_local = "Conservar configuración local" if language == "es" else "Keep local configuration"
    cancel = "Cancelar importación" if language == "es" else "Cancel import"
    assert f'<option value="keep_local">{keep_local}</option>'.encode() in body
    assert f'<option value="cancel">{cancel}</option>'.encode() in body
    assert b'name="decision_0"' in body
    form = _form(body)
    form["decision_0"] = "keep_local"
    form.pop("ack_v8")
    assert _request(server, "POST", ROOT + "/apply", cookie=cookie, form=form)[0] == 200
    assert _files(store.path.parent) == before
    _, _, page = _request(server, "GET", ROOT, cookie=cookie)
    _, _, body = _post(server, cookie, _document(), _csrf(page))
    form = _form(body)
    form["action"] = "cancel"
    form.pop("confirm")
    status, _, result = _request(server, "POST", ROOT + "/apply", cookie=cookie, form=form)
    assert status == 200
    if language == "es":
        assert "Importación cancelada".encode() in result
        assert b"No se ha instalado ninguna emisora." in result
    else:
        assert b"Import cancelled" in result
        assert b"No sources were installed." in result
    assert _files(store.path.parent) == before


@pytest.mark.parametrize("language", ["en", "es"])
@pytest.mark.parametrize("version", [6, 7])
def test_http_schema_upgrade_warning_and_acknowledgement(
    installation, monkeypatch, version, language
):
    server, cookie, store, service, client, state, page = installation
    cookie += f"; news_playlist_language={language}"
    state = ManagedState(schema_version=version)
    store.save(state)
    before = _files(store.path.parent)
    flags = _guard(monkeypatch, service, server)
    _, _, body = _post(server, cookie, _document(), _csrf(page))
    if language == "es":
        assert "Las imágenes antiguas no pueden leer v8".encode() in body
        assert b"copia de seguridad completa de producci" in body
        assert "Confirmar esta importación".encode() in body
        assert b"Emisora importada" in body
        assert b"No se ha instalado nada." in body
        assert b"ID del programa de Spotify determina la identidad" in body
    else:
        assert b"Older images cannot" in body and b"complete production backup" in body
    assert b'name="ack_v8" value="1" required' in body
    assert b'name="confirm" value="1" required' in body
    assert_valid_admin_html(body.decode())
    assert _files(store.path.parent) == before
    form = _form(body)
    form.pop("ack_v8")
    assert _request(server, "POST", ROOT + "/apply", cookie=cookie, form=form)[0] == 409
    assert _files(store.path.parent) == before
    _, _, page = _request(server, "GET", ROOT, cookie=cookie)
    _, _, body = _post(server, cookie, _document(), _csrf(page))
    flags["allow_save"] = True
    assert _request(server, "POST", ROOT + "/apply", cookie=cookie, form=_form(body))[0] == 200
    assert store.load_readonly().schema_version == 8 and flags["saves"] == 1


@pytest.mark.parametrize(
    "document,expected",
    [(b"{", 400), (b"x" * (256 * 1024 + 1), 400), (b"x" * (256 * 1024 + 8193), 413)],
)
def test_bad_or_oversized_upload_has_no_side_effects(installation, monkeypatch, document, expected):
    server, cookie, store, service, client, state, page = installation
    before = _files(store.path.parent)
    _guard(monkeypatch, service, server)
    assert _post(server, cookie, document, _csrf(page))[0] == expected
    assert _files(store.path.parent) == before


@pytest.mark.parametrize("language", ["en", "es"])
def test_unsupported_capability_is_visible_but_apply_is_rejected(
    installation, monkeypatch, language
):
    server, cookie, store, service, client, state, page = installation
    cookie += f"; news_playlist_language={language}"
    _guard(monkeypatch, service, server)
    payload = json.loads(_document())
    payload["sources"][0]["processing"]["parser"]["id"] = "private-error-sentinel"
    before = _files(store.path.parent)
    status, _, body = _post(server, cookie, json.dumps(payload).encode(), _csrf(page))
    assert status == 200 and b"unsupported" in body
    if language == "es":
        assert "La aplicación está bloqueada".encode() in body
        assert b"Emisoras no compatibles en el documento: 1." in body
        assert b'<span lang="es">Analizador</span>' in body
        assert b'<span lang="es">Capacidad desconocida</span>' in body
        assert b"No se puede instalar ninguna emisora de este lote." in body
        assert "Cancelar importación".encode() in body
    else:
        assert b"Apply is blocked" in body
        assert b"Parser: Unknown capability" in body
    assert b'name="ack_v8"' not in body and b'name="confirm"' not in body
    assert b"private-error-sentinel" not in body
    assert b'value="apply"' not in body
    assert_valid_admin_html(body.decode())
    # A forged confirmation cannot bypass the strict installation decoder.
    status, _, response = _request(server, "POST", ROOT + "/apply", cookie=cookie, form=_form(body))
    assert status == 422 and b"private-error-sentinel" not in response
    expected = (
        "La capacidad de la emisora no es compatible. No se ha importado nada."
        if language == "es"
        else "Source capability is unsupported. Nothing was imported."
    )
    assert expected.encode() == response
    assert _files(store.path.parent) == before


def test_import_escapes_untrusted_names_and_is_available_without_oauth_service(
    installation, monkeypatch
):
    server, cookie, store, service, client, state, page = installation
    flags = _guard(monkeypatch, service, server)
    monkeypatch.setattr(server.RequestHandlerClass, "source_admin_service", None)
    monkeypatch.setattr(server.RequestHandlerClass, "managed_admin_service", None)
    name = '<script>alert("x")</script>'
    before = _files(store.path.parent)
    status, _, body = _post(server, cookie, _document(display_name=name), _csrf(page))
    assert status == 500 and b"Source configuration is unavailable" in body
    assert _files(store.path.parent) == before
    # The historical bridge is explicit fixture setup, not a preview side effect.
    V11OperationalStore(store.path.parent).initialize_from_legacy()
    page = _request(server, "GET", ROOT, cookie=cookie)[2]
    before = _files(store.path.parent)
    status, _, body = _post(server, cookie, _document(display_name=name), _csrf(page))
    assert status == 200
    assert name.encode() not in body and b"&lt;script&gt;" in body
    assert_valid_admin_html(body.decode())
    assert _files(store.path.parent) == before
    flags["allow_save"] = True
    status, _, body = _request(server, "POST", ROOT + "/apply", cookie=cookie, form=_form(body))
    assert status == 200 and client.calls == []


@pytest.mark.parametrize(
    "headers",
    [
        {"Transfer-Encoding": "chunked"},
        {"Content-Length": "-1"},
        {"Content-Length": "abc"},
        {"Content-Length": "0"},
        {"Content-Type": "application/json"},
    ],
)
def test_strict_upload_headers_are_rejected_before_configuration(
    installation, monkeypatch, headers
):
    server, cookie, store, service, client, state, page = installation
    _guard(monkeypatch, service, server)

    def forbidden(*args, **kwargs):
        pytest.fail("Invalid upload must not read state")

    monkeypatch.setattr(store, "load_readonly", forbidden)
    assert _post(server, cookie, _document(), _csrf(page), modify=headers)[0] in {400, 413}


def test_post_replace_error_is_reported_with_readback_and_without_second_save(
    installation, monkeypatch
):
    from news_bulletin_playlist import managed_state

    server, cookie, store, service, client, state, page = installation
    flags = _guard(monkeypatch, service, server)
    _, _, body = _post(server, cookie, _document(), _csrf(page))

    def interrupted(*args, **kwargs):
        raise OSError("private-storage-sentinel")

    monkeypatch.setattr(managed_state, "fsync_directory", interrupted)
    flags["allow_save"] = True
    status, _, result = _request(server, "POST", ROOT + "/apply", cookie=cookie, form=_form(body))
    assert status == 200 and b"Readback confirms" in result
    assert b"private-storage-sentinel" not in result and flags["saves"] == 1
    assert len(store.load_readonly().sources) == len(state.sources) + 1


def test_full_hundred_conflict_decisions_fit_existing_confirmation_form_limit(
    installation, monkeypatch
):
    from _managed_fixtures import _source

    from news_bulletin_playlist.managed_state import InstalledSource, source_definition

    server, cookie, store, service, client, state, page = installation
    definitions = tuple(source_definition(_source("I" + str(i).zfill(21))) for i in range(100))
    store.save(
        ManagedState(
            schema_version=8, sources=tuple(InstalledSource.from_definition(s) for s in definitions)
        )
    )
    document = export_sources(
        tuple(replace(s, display_name="Foreign " + str(i)) for i, s in enumerate(definitions))
    )
    _guard(monkeypatch, service, server)
    status, _, body = _post(server, cookie, document, _csrf(page))
    assert status == 200
    form = _form(body)
    form.update({f"decision_{i}": "keep_local" for i in range(100)})
    status, _, result = _request(server, "POST", ROOT + "/apply", cookie=cookie, form=form)
    assert status == 200 and b"No configuration was written" in result


def test_preview_capacity_returns_retry_guidance_without_writes(installation, monkeypatch):
    from news_bulletin_playlist.admin_session import (
        MAX_SOURCE_IMPORT_PREVIEWS,
        admin_session_manager_for,
    )

    server, cookie, store, service, client, state, page = installation
    manager = admin_session_manager_for(server.RequestHandlerClass.admin_security)
    occupied = []
    for _ in range(MAX_SOURCE_IMPORT_PREVIEWS):
        session = manager.create_session()
        occupied.append(session)
        manager.stage_source_import(session, _document(), "configuration")
    before = _files(store.path.parent)
    _guard(monkeypatch, service, server)
    status, _, body = _post(server, cookie, _document(), _csrf(page))
    assert status == 503
    assert b"Too many source previews; cancel an existing preview or try later" in body
    assert _files(store.path.parent) == before
    # Once a slot is freed, the operator can submit a new preview normally.
    manager.invalidate_session(occupied[0])
    _, _, page = _request(server, "GET", ROOT, cookie=cookie)
    assert _post(server, cookie, _document(), _csrf(page))[0] == 200
    assert _files(store.path.parent) == before


@pytest.mark.parametrize(
    "capability", ["parser", "temporal_strategy", "public_release_mode", "collection_filter"]
)
@pytest.mark.parametrize("change", ["id", "version", "parameters"])
def test_preview_diagnoses_each_unsupported_contract_and_blocks_forged_apply(
    installation, monkeypatch, capability, change
):
    server, cookie, store, service, client, state, page = installation
    before = _files(store.path.parent)
    _guard(monkeypatch, service, server)
    payload = json.loads(_document(display_name="<script>preview-name</script>"))
    processing = payload["sources"][0]["processing"]
    if capability == "collection_filter":
        processing[capability] = {"id": "un_news_es_minutes", "version": 1, "parameters": {}}
    processing[capability][change] = {
        "id": "<script>private-capability</script>",
        "version": 2,
        "parameters": {"private-parameter": "untrusted-value"},
    }[change]
    status, _, body = _post(server, cookie, json.dumps(payload).encode(), _csrf(page))
    assert status == 200 and b"unsupported" in body and b"Apply is blocked" in body
    category = {
        "parser": "Parser",
        "temporal_strategy": "Temporal strategy",
        "public_release_mode": "Public release policy",
        "collection_filter": "Collection filter",
    }[capability]
    reason = {
        "id": "Unknown capability",
        "version": "Unsupported version",
        "parameters": "Unsupported parameters",
    }[change]
    assert f"{category}: {reason}".encode() in body
    assert b"foreign_source" in body and ("B" * 22).encode() in body
    assert b"&lt;script&gt;preview-name&lt;/script&gt;" in body
    assert b"<script>preview-name</script>" not in body
    assert b"private-capability" not in body and b"private-parameter" not in body
    assert b'value="apply"' not in body and b'name="ack_v8"' not in body
    assert b'name="decision_0"' not in body
    assert_valid_admin_html(body.decode())
    form = _form(body)
    form["decision_0"] = "keep_local"  # no hidden/UI decision can bypass strict apply

    def forbidden(*args, **kwargs):
        pytest.fail("Unsupported apply must fail before local reads")

    monkeypatch.setattr(store, "load_readonly", forbidden)
    status, _, response = _request(server, "POST", ROOT + "/apply", cookie=cookie, form=form)
    assert status == 422 and b"private-capability" not in response
    assert _files(store.path.parent) == before and client.calls == []


@pytest.mark.parametrize("category", ["parser", "collection_filter"])
def test_preview_reports_missing_installed_registry_capability(installation, monkeypatch, category):
    from news_bulletin_playlist.registry import COLLECTION_FILTERS, TITLE_PARSERS

    server, cookie, store, service, client, state, page = installation
    # A missing local installed parser makes its state unreadable. Use unchanged
    # legacy state to isolate the incoming capability's registry availability.
    store.save(ManagedState())
    payload = json.loads(_document())
    if category == "collection_filter":
        payload["sources"][0]["processing"][category] = {
            "id": "un_news_es_minutes",
            "version": 1,
            "parameters": {},
        }
    before = _files(store.path.parent)
    _guard(monkeypatch, service, server)
    monkeypatch.delitem(
        TITLE_PARSERS if category == "parser" else COLLECTION_FILTERS,
        "ser" if category == "parser" else "un_news_es_minutes",
    )
    status, _, body = _post(server, cookie, json.dumps(payload).encode(), _csrf(page))
    assert status == 200 and b"Capability not installed" in body
    assert _request(server, "POST", ROOT + "/apply", cookie=cookie, form=_form(body))[0] == 422
    assert _files(store.path.parent) == before


def test_mixed_preview_renders_all_statuses_and_no_partial_apply(installation, monkeypatch):
    server, cookie, store, service, client, state, page = installation
    before = _files(store.path.parent)
    _guard(monkeypatch, service, server)
    status, _, body = _post(server, cookie, _mixed_document(), _csrf(page))
    assert status == 200
    for status in ("create", "reuse", "identical", "conflict", "unsupported"):
        assert status.encode() in body
    assert b'value="apply"' not in body
    assert_valid_admin_html(body.decode())
    form = _form(body)
    form.update({f"decision_{i}": "keep_local" for i in range(5)})
    assert _request(server, "POST", ROOT + "/apply", cookie=cookie, form=form)[0] == 422
    assert _files(store.path.parent) == before and client.calls == []


def test_multiple_unsupported_rows_remain_deterministic_and_cancellable(installation, monkeypatch):
    server, cookie, store, service, client, state, page = installation
    payload = json.loads(_document())
    second = json.loads(_document())["sources"][0]
    second.update(original_id="second-source", spotify_show_id="A" * 22)
    second["processing"]["temporal_strategy"]["version"] = 2
    payload["sources"][0]["processing"]["parser"]["parameters"] = {"unknown": "value"}
    payload["sources"].append(second)
    before = _files(store.path.parent)
    _guard(monkeypatch, service, server)
    status, _, body = _post(server, cookie, json.dumps(payload).encode(), _csrf(page))
    assert status == 200 and b"2 unsupported source(s)" in body
    assert body.index(b"second-source") < body.index(b"foreign_source")
    assert b"Temporal strategy: Unsupported version" in body
    assert b"Parser: Unsupported parameters" in body
    form = _form(body)
    form["action"] = "cancel"
    form.pop("confirm")
    assert _request(server, "POST", ROOT + "/apply", cookie=cookie, form=form)[0] == 200
    assert _files(store.path.parent) == before


@pytest.mark.parametrize(
    "problem", ["metadata", "capability_shape", "duplicate_show", "duplicate_id"]
)
def test_unsupported_does_not_mask_invalid_uploaded_batch(installation, monkeypatch, problem):
    server, cookie, store, service, client, state, page = installation
    payload = json.loads(_document())
    payload["sources"][0]["processing"]["parser"]["id"] = "unknown"
    if problem == "metadata":
        payload["sources"][0]["enabled"] = "true"
    elif problem == "capability_shape":
        payload["sources"][0]["processing"]["public_release_mode"]["version"] = False
    else:
        second = json.loads(_document())["sources"][0]
        if problem == "duplicate_show":
            second["original_id"] = "other-id"
        else:
            second["spotify_show_id"] = "D" * 22
        payload["sources"].append(second)
    before = _files(store.path.parent)
    _guard(monkeypatch, service, server)

    def forbidden(*args, **kwargs):
        pytest.fail("Malformed preview must fail before state reads")

    monkeypatch.setattr(store, "load_readonly", forbidden)
    status, _, body = _post(server, cookie, json.dumps(payload).encode(), _csrf(page))
    assert status == 400 and b'value="apply"' not in body
    assert _files(store.path.parent) == before


@pytest.mark.parametrize("language", ["en", "es"])
@pytest.mark.parametrize("recovered", [False, True])
def test_source_import_result_durability_guidance(language, recovered):
    from news_bulletin_playlist.source_import import SourceImportResult, SourceImportRow
    from news_bulletin_playlist.source_import_web import render_source_import_result
    from news_bulletin_playlist.web_locale import web_locale

    source = BUILTIN_CATALOG.sources[0]
    row = SourceImportRow(source, source.id, "create")
    result = SourceImportResult((row,), 1, recovered=recovered)
    with web_locale(language):
        body = render_source_import_result(result, lan_mode=False).decode()
    assert_valid_admin_html(body)
    assert str(source.id) in body and ">create</td>" in body
    note = (
        "Comprueba el estado del almacenamiento antes de reiniciar."
        if language == "es"
        else "Verify storage health before restarting."
    )
    assert (note in body) is recovered
    if recovered:
        expected = (
            "no se ha intentado guardar por segunda vez"
            if language == "es"
            else "no second save was attempted"
        )
        assert expected in body
