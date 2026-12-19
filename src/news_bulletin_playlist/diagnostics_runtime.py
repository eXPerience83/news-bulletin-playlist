"""Compose authenticated diagnostics into the production runtime without provider raw data."""

from __future__ import annotations

import hashlib
import html
import os
import re
import threading
import urllib.parse
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta, tzinfo
from http import HTTPStatus
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from news_bulletin_playlist import __version__, engine_runtime
from news_bulletin_playlist.admin_session import (
    SourceImportCapacityError,
    SourceInspectionContext,
    admin_session_manager_for,
)
from news_bulletin_playlist.admin_web import render_admin_shell
from news_bulletin_playlist.build_info import build_revision as resolve_build_revision
from news_bulletin_playlist.catalog import BUILTIN_CATALOG
from news_bulletin_playlist.configuration_export import (
    ConfigurationExportError,
    export_configuration,
)
from news_bulletin_playlist.custom_cover_assets import CustomCoverAssetError
from news_bulletin_playlist.diagnostics import (
    MAX_DIAGNOSTIC_EXPORT_EVENTS,
    DiagnosticEvent,
    DiagnosticSeverity,
)
from news_bulletin_playlist.diagnostics_live import LIVE_SCRIPT, LIVE_SCRIPT_PATH
from news_bulletin_playlist.diagnostics_web import (
    DiagnosticFilters,
    build_diagnostic_bundle,
    parse_diagnostic_filters,
    render_clear_diagnostics_page,
    render_diagnostics_fragment,
    render_diagnostics_page,
)
from news_bulletin_playlist.engine import EngineCycleResult, OperationalStatus
from news_bulletin_playlist.managed_admin import (
    ManagedAdminError,
    ManagedAdminService,
    ManagedAdminSnapshot,
)
from news_bulletin_playlist.managed_admin_web import (
    duration_minutes_from_form,
    playlist_id_from_form,
    single_form_value,
)
from news_bulletin_playlist.managed_provisioning import (
    MANAGED_PROVISIONING_FILENAME,
    ProvisioningJournal,
    ProvisioningJournalError,
)
from news_bulletin_playlist.managed_state import (
    ManagedStateError,
    effective_sources,
)
from news_bulletin_playlist.migrated_covers import MigratedCoverError
from news_bulletin_playlist.models import ParserId
from news_bulletin_playlist.owner_inventory_export import OwnerExportError, export_owner_inventory
from news_bulletin_playlist.persistence import PersistenceError
from news_bulletin_playlist.playlist_bundle import PlaylistBundleError
from news_bulletin_playlist.playlist_import import (
    LinkedPlaylistImportPlan,
    PlaylistImportError,
    PlaylistImportService,
)
from news_bulletin_playlist.playlist_import_web import (
    imported_draft_editor,
    preview_linked_page,
    preview_page,
    result_linked_page,
    result_page,
    upload_page,
)
from news_bulletin_playlist.portable_playlist_metadata import parse_exception, strict_json
from news_bulletin_playlist.portable_playlists import (
    MAX_PLAYLIST_ZIP_BYTES,
    PlaylistExportError,
    PlaylistExportService,
    PortableCoverLoader,
)
from news_bulletin_playlist.portable_playlists_web import render_identity_confirmation
from news_bulletin_playlist.portable_sources import (
    PortableSourceError,
    UnsupportedSourceCapability,
    export_sources,
)
from news_bulletin_playlist.runtime import (
    DEFAULT_DATA_DIR,
    DEFAULT_HEALTH_HOST,
    DEFAULT_HEALTH_PORT,
    _data_dir_ready,
)
from news_bulletin_playlist.scheduler_interval import SchedulerIntervalSetting
from news_bulletin_playlist.scheduler_interval_web import scheduler_interval_summary
from news_bulletin_playlist.source_admin import (
    EngineCycleBusyError,
    NoSourcesToExportError,
    SourceDisableError,
    SourceMutationError,
    SourceReferencedError,
    export_source_configuration,
)
from news_bulletin_playlist.source_admin_web import (
    render_new_source_page,
    render_source_review_page,
)
from news_bulletin_playlist.source_audit_jobs import AuditJobBusyError, SourceAuditJobs
from news_bulletin_playlist.source_import import (
    SourceImportError,
    SourceImportService,
    SourceImportWriteError,
    StaleSourceImport,
)
from news_bulletin_playlist.source_import_web import (
    MAX_SOURCE_IMPORT_MULTIPART_BYTES,
    SourceImportUploadTooLarge,
    parse_source_import_upload,
    render_source_import_preview,
    render_source_import_result,
    render_source_import_upload,
)
from news_bulletin_playlist.source_inspection import (
    InspectionFailure,
    SourceInspectionError,
    serialize_source_inspection,
)
from news_bulletin_playlist.source_intake import SourceIntakeError, SourceIntakeFailure
from news_bulletin_playlist.sources_admin_web import (
    render_builtin_public_release_page,
    render_delete_source_page,
    render_edit_source_page,
    render_sources_page,
)
from news_bulletin_playlist.spotify.auth import AuthorizationState
from news_bulletin_playlist.spotify.authorization_display import authorization_state_label
from news_bulletin_playlist.spotify_metrics import (
    SpotifyRequestMetrics,
    SpotifyRequestMetricsSnapshot,
)
from news_bulletin_playlist.v11_managed_adapter import (
    ForwardOnlyManagedStateStore,
    open_managed_state_store,
    open_managed_state_store_readonly,
)
from news_bulletin_playlist.v11_operational_codec import parse_v11_operational
from news_bulletin_playlist.web_locale import current_language, tr, tr_html
from news_bulletin_playlist.web_ui import (
    BadgeTone,
    appearance_selection,
    playlist_overflow_warning,
    render_preferences,
    status_badge,
    web_preferences,
    web_ui_styles,
)


class DiagnosticOperationalHealthHandler(engine_runtime.OperationalHealthHandler):
    """Add private diagnostic routes and keep detailed failures off the public page."""

    diagnostic_timezone: tzinfo = UTC
    diagnostic_timezone_label = "UTC"
    build_revision = "dev"
    source_audit_jobs: SourceAuditJobs | None = None
    spotify_request_metrics: SpotifyRequestMetrics | None = None

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        with web_preferences(self.headers.get("Cookie")):
            self._get_with_preferences()

    def _get_with_preferences(self) -> None:
        try:
            parsed = urllib.parse.urlsplit(self.path)
        except ValueError:
            self._reply(HTTPStatus.BAD_REQUEST, tr("Invalid request").encode("utf-8"))
            return

        if parsed.path == "/appearance":
            try:
                if parsed.fragment:
                    raise ValueError("Invalid appearance selection")
                location, cookie = appearance_selection(parsed.query)
            except ValueError:
                self._reply(
                    HTTPStatus.BAD_REQUEST,
                    tr("Invalid appearance selection").encode("utf-8"),
                    content_type="text/plain; charset=utf-8",
                )
            else:
                self._reply(
                    HTTPStatus.SEE_OTHER,
                    b"",
                    extra_headers={"Location": location, "Set-Cookie": cookie},
                )
            return
        if parsed.path == "/":
            self._serve_safe_public_status()
            return
        if parsed.path == "/admin/playlists/imported/edit":
            security = self._require_admin()
            if security is not None:
                try:
                    values = urllib.parse.parse_qs(
                        parsed.query, strict_parsing=True, max_num_fields=1
                    )
                    if (
                        parsed.fragment
                        or len(parsed.query) > 128
                        or set(values) != {"id"}
                        or len(values["id"]) != 1
                        or re.fullmatch(r"custom_[a-z0-9][a-z0-9_]{0,55}", values["id"][0]) is None
                    ):
                        raise ValueError
                    service = self._source_import_service(readonly=True)
                    with service.synchronization.hold():
                        draft = next(
                            (
                                t
                                for t in service.store.load_readonly().templates
                                if t.id == values["id"][0]
                            ),
                            None,
                        )
                        if draft is None or draft.portable_metadata is None:
                            raise ValueError
                        hold_text = tr_html(
                            "Startup inspection hold is active. "
                            "Imported draft edits and Spotify writes are locked."
                        )
                        hold_notice = (
                            f'<div class="notice" role="status">{hold_text}</div>'
                            if self.inspection_hold
                            else ""
                        )
                        page = render_admin_shell(
                            title="Edit imported draft",
                            active_tab="playlists",
                            intro=(
                                "Local portable draft. NEW Spotify creation requires "
                                "confirmation; EXISTING destination relinking requires "
                                "ownership verification."
                            ),
                            body_html=(
                                hold_notice
                                + imported_draft_editor(draft, security.issue_csrf_token())
                            ),
                        )
                    self._reply(HTTPStatus.OK, page)
                except ValueError, ManagedStateError, OSError:
                    self._source_error(
                        HTTPStatus.BAD_REQUEST,
                        "Imported draft is unavailable or selection is invalid",
                    )
            return
        if parsed.path == "/admin/playlists/import":
            security = self._require_admin()
            if security is not None:
                if parsed.query or parsed.fragment:
                    self._source_error(HTTPStatus.BAD_REQUEST, "Invalid playlist import request")
                else:
                    self._reply(
                        HTTPStatus.OK,
                        upload_page(
                            security.issue_csrf_token(), inspection_hold=self.inspection_hold
                        ),
                    )
            return
        if parsed.path == "/admin/playlists/export-configuration.zip":
            self._serve_configuration_export(parsed.query, parsed.fragment)
            return
        if parsed.path == "/admin/playlists/owner-inventory.json":
            self._serve_owner_inventory(parsed.query, parsed.fragment)
            return
        if parsed.path in {
            "/admin/playlists/export.zip",
            "/admin/playlists/export-all.zip",
            "/admin/playlists/portable/prepare",
        }:
            self._serve_portable_playlist(parsed.path, parsed.query)
            return
        if parsed.path == "/admin/sources":
            self._serve_sources(parsed.query)
            return
        if parsed.path == "/admin/sources/export.json":
            self._serve_source_configuration(parsed.query)
            return
        if parsed.path == "/admin/sources/preset.json":
            self._serve_source_preset(parsed.query)
            return
        if parsed.path == "/admin/sources/import":
            security = self._require_admin()
            if security is not None:
                if parsed.query or parsed.fragment:
                    self._source_error(HTTPStatus.BAD_REQUEST, "Invalid import request")
                else:
                    self._reply(
                        HTTPStatus.OK,
                        render_source_import_upload(
                            csrf_token=security.issue_csrf_token(),
                            lan_mode=self._is_lan_admin_mode(),
                        ),
                    )
            return
        if parsed.path == "/admin/sources/new":
            self._serve_source_new()
            return
        if parsed.path == "/admin/sources/edit":
            self._serve_source_edit(parsed.query)
            return
        if parsed.path == "/admin/sources/delete":
            self._serve_source_delete(parsed.query)
            return
        if parsed.path == "/admin/sources/audits/status":
            self._serve_audit_job(parsed.query, download=False)
            return
        if parsed.path == "/admin/sources/audits/download":
            self._serve_audit_job(parsed.query, download=True)
            return
        if parsed.path == "/admin/sources/inspection-report.json":
            self._serve_source_report()
            return
        if parsed.path == LIVE_SCRIPT_PATH and not parsed.query and not parsed.fragment:
            self._reply(HTTPStatus.OK, LIVE_SCRIPT, content_type="text/javascript; charset=utf-8")
            return
        if parsed.path == "/admin/diagnostics/clear":
            self._serve_clear_diagnostics(parsed.query, parsed.fragment)
            return
        if parsed.path == "/admin/diagnostics/live":
            self._serve_diagnostics_live(parsed.query)
            return
        if parsed.path == "/admin/diagnostics":
            self._serve_diagnostics(parsed.query)
            return
        if parsed.path == "/admin/diagnostics/export.zip":
            self._serve_diagnostics_export(parsed.query)
            return
        super().do_GET()

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        with web_preferences(self.headers.get("Cookie")):
            self._post_with_preferences()

    def _post_with_preferences(self) -> None:
        # Local login/logout sessions are necessary to reach read-only Admin
        # after a restart; all configuration and provider writes remain locked.
        if self.inspection_hold and self.path not in {"/admin/login", "/admin/logout"}:
            self._inspection_locked()
            return
        try:
            path = urllib.parse.urlsplit(self.path).path
        except ValueError:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid request")
            return
        if path in {
            "/admin/playlists/import/preview",
            "/admin/playlists/import/apply",
            "/admin/playlists/import/v2/preview",
            "/admin/playlists/import/v2/apply",
        }:
            # Reject bookmarked legacy endpoints without reading their bodies,
            # opening a store, or consuming an import preview.
            self.close_connection = True
            if self._require_admin() is not None:
                self._source_error(
                    HTTPStatus.GONE, "Legacy playlist ZIP v1/v2 is retired; use ZIP v3"
                )
            return
        if path in {
            "/admin/playlists/import/v3/preview",
            "/admin/playlists/import/v3/apply",
            "/admin/playlists/import/v3/linked/apply",
            "/admin/playlists/imported/update",
        }:
            self._handle_playlist_import(path)
            return
        if path == "/admin/playlists/portable/prepare":
            self._prepare_portable_playlist()
            return
        if path in {"/admin/sources/import/preview", "/admin/sources/import/apply"}:
            self._handle_source_import(path)
            return
        if path in {"/admin/sources/inspect", "/admin/sources/create"}:
            self._handle_source_post(path)
            return
        if path == "/admin/sources/audit":
            self._handle_source_audit()
            return
        if path == "/admin/sources/audits/export":
            self._handle_source_audit_export()
            return
        if path == "/admin/sources/audits/cancel":
            self._handle_audit_job_cancel()
            return
        if path in {
            "/admin/sources/update",
            "/admin/sources/set-enabled",
            "/admin/sources/public-release-mode",
        }:
            self._handle_source_mutation(path)
            return
        if path == "/admin/diagnostics/clear":
            self._handle_clear_diagnostics()
            return
        if path == "/admin/sources/delete":
            self._handle_source_delete()
            return
        if path == "/admin/sources/retired/cleanup":
            self._handle_retired_source_cleanup()
            return
        super().do_POST()

    def _handle_playlist_import(self, path: str) -> None:
        security = self._require_admin()
        if security is None:
            return
        try:
            parsed = urllib.parse.urlsplit(self.path)
            lengths = self.headers.get_all("Content-Length", [])
            types = self.headers.get_all("Content-Type", [])
            if (
                parsed.query
                or parsed.fragment
                or self.headers.get_all("Transfer-Encoding")
                or len(lengths) != 1
                or len(types) != 1
                or re.fullmatch(r"[0-9]{1,9}", lengths[0]) is None
            ):
                raise ValueError("Invalid playlist import headers")
            preview = path.endswith("/preview")
            edit = path.endswith("/update")
            linked = path.endswith("/linked/apply")
            document_limit = MAX_PLAYLIST_ZIP_BYTES
            limit = document_limit + 8192 if preview else 2 * 1024 * 1024 if edit else 4096
            length = int(lengths[0])
            if not 0 < length <= limit:
                self.close_connection = True
                self._source_error(
                    HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Playlist import request exceeds limits"
                )
                return
            source_service = self._source_import_service(readonly=preview)
            service = PlaylistImportService(
                source_service.store,
                source_service.synchronization,
                source_service.provisioning,
                PortableCoverLoader(self.data_dir),
            )
            if preview:
                body = self.rfile.read(length)
                if len(body) != length:
                    raise ValueError("Truncated upload")
                token, document = parse_source_import_upload(
                    types[0],
                    body,
                    document_limit=document_limit,
                    content_types=frozenset({"application/zip", "application/octet-stream"}),
                )
                if not security.consume_csrf_token(token):
                    self._source_error(
                        HTTPStatus.FORBIDDEN, "Administration form validation failed"
                    )
                    return
                planned = service.preview_archive(document)
                staged = security.stage_playlist_import(document, planned.sources.fingerprint)
                if isinstance(planned, LinkedPlaylistImportPlan):
                    page = preview_linked_page(
                        planned, staged.preview_id, security.issue_csrf_token()
                    )
                else:
                    page = preview_page(planned, staged.preview_id, security.issue_csrf_token())
                self._reply(HTTPStatus.OK, page)
                return
            form = self._read_form(max_bytes=limit)
            if not security.consume_csrf_token(single_form_value(form, "csrf_token")):
                self._source_error(HTTPStatus.FORBIDDEN, "Administration form validation failed")
                return
            if edit:
                self._update_imported_draft(source_service, form)
                self._reply(
                    HTTPStatus.OK,
                    render_admin_shell(
                        title="Draft saved",
                        active_tab="playlists",
                        intro="Local configuration saved; Spotify is unchanged.",
                        body_html=f'<p><a href="/admin/">{tr_html("Back to playlists")}</a></p>',
                    ),
                )
                return
            for name, values in form.items():
                if len(values) != 1 or (
                    name not in {"csrf_token", "preview_id", "action", "confirm", "ack_schema"}
                    and re.fullmatch(r"decision_(?:0|[1-9][0-9]?)", name) is None
                ):
                    raise ValueError("Invalid playlist import confirmation")
            preview_id = single_form_value(form, "preview_id")
            if re.fullmatch(r"[A-Za-z0-9_-]{20,128}", preview_id) is None:
                raise ValueError("Invalid preview reference")
            context = security.take_playlist_import(preview_id)
            if context is None:
                raise PlaylistImportError("Preview expired or unavailable; upload a new preview")
            if linked:
                if set(form) not in (
                    {"csrf_token", "preview_id", "action"},
                    {"csrf_token", "preview_id", "action", "confirm"},
                    {"csrf_token", "preview_id", "action", "confirm", "ack_schema"},
                ):
                    raise ValueError("Invalid linked ZIP v3 confirmation fields")
                action = single_form_value(form, "action")
                if action == "cancel":
                    self._reply(HTTPStatus.OK, result_linked_page(None))
                    return
                if (
                    action != "apply"
                    or form.get("confirm") != ["1"]
                    or form.get("ack_schema", ["0"]) not in (["0"], ["1"])
                ):
                    raise ValueError("Explicit linked ZIP v3 confirmation is required")
                result_linked = service.apply_linked(
                    context.document,
                    context.fingerprint,
                    confirm_schema=form.get("ack_schema") == ["1"],
                )
                self._reply(HTTPStatus.OK, result_linked_page(result_linked))
                return
            decisions = {
                int(k.removeprefix("decision_")): v[0]
                for k, v in form.items()
                if k.startswith("decision_")
            }
            action = single_form_value(form, "action")
            if action not in {"apply", "cancel"} or any(
                v not in {"keep_local", "cancel"} for v in decisions.values()
            ):
                raise ValueError("Invalid import decision")
            if action == "cancel" or "cancel" in decisions.values():
                self._reply(HTTPStatus.OK, result_page(None))
                return
            if form.get("confirm") != ["1"] or form.get("ack_schema", ["0"]) not in (["0"], ["1"]):
                raise ValueError("Explicit confirmation is required")
            result = service.apply(
                context.document,
                context.fingerprint,
                keep_local=frozenset(decisions),
                confirm_schema=form.get("ack_schema") == ["1"],
            )
            self._reply(HTTPStatus.OK, result_page(result))
        except PlaylistBundleError as exc:
            self._source_error(
                HTTPStatus.BAD_REQUEST,
                str(exc) + ". Only playlist ZIP v3 is supported. Nothing was installed",
            )
        except PlaylistImportError as exc:
            self._source_error(HTTPStatus.CONFLICT, str(exc))
        except UnsupportedSourceCapability:
            self._source_error(
                HTTPStatus.UNPROCESSABLE_ENTITY,
                "Unsupported capabilities block the entire playlist",
            )
        except SourceImportError, ManagedAdminError:
            self._source_error(
                HTTPStatus.CONFLICT,
                "Playlist candidate is incompatible with local references or policy",
            )
        except (
            ManagedStateError,
            ProvisioningJournalError,
            OSError,
            CustomCoverAssetError,
            MigratedCoverError,
        ):
            self._source_error(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "Playlist configuration or artwork persistence is unavailable; "
                "inspect state before retrying",
            )
        except SourceImportCapacityError:
            self._source_error(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "Too many import previews; cancel one or retry later",
            )
        except SourceImportUploadTooLarge:
            self._source_error(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Playlist ZIP exceeds version size limit"
            )
        except ValueError, RecursionError, OverflowError:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid playlist import or draft fields")

    def _update_imported_draft(
        self, source_service: SourceImportService, form: Mapping[str, list[str]]
    ) -> None:
        allowed = {
            "csrf_token",
            "template_id",
            "fingerprint",
            "display_name",
            "description",
            "source_ids",
            "countries",
            "languages",
            "retention_hours",
            "max_episodes",
            "min_seconds",
            "max_seconds",
            "exceptions",
            "cover_id",
        }
        if (
            not allowed <= set(form)
            or set(form) - allowed - {"hidden"}
            or any(len(v) != 1 for v in form.values())
            or form.get("hidden", ["0"]) not in (["0"], ["1"])
        ):
            raise ValueError("Invalid imported draft fields")
        with source_service.synchronization.hold():
            state = source_service.store.load_readonly()
            draft = next(
                (t for t in state.templates if t.id == single_form_value(form, "template_id")), None
            )
            if (
                draft is None
                or draft.portable_metadata is None
                or hashlib.sha256(repr(draft).encode()).hexdigest()
                != single_form_value(form, "fingerprint")
            ):
                raise PlaylistImportError("Draft changed or is unavailable; reload before editing")

            def submitted_text(field: str) -> str:
                supplied = single_form_value(form, field, required=field != "description")
                current = getattr(draft, field)
                normalized = supplied.replace("\r\n", "\n").replace("\r", "\n")
                original = current.replace("\r\n", "\n").replace("\r", "\n")
                # A browser normalizes textarea newlines even on an unchanged Save.
                return current if normalized == original else normalized

            raw = strict_json(single_form_value(form, "exceptions").encode("utf-8"))
            if not isinstance(raw, list) or len(raw) > 100:
                raise ValueError("Invalid duration exceptions")
            # This service performs local validation/save only; no operational snapshot.
            admin = ManagedAdminService(
                source_service.store,
                catalog=source_service.store.catalog,
                cover_loader=PortableCoverLoader(self.data_dir).store.load,
            )
            admin.update_local_template(
                draft.id,
                display_name=submitted_text("display_name"),
                description=submitted_text("description"),
                cover_id=single_form_value(form, "cover_id"),
                source_ids=single_form_value(form, "source_ids").splitlines(),
                countries=tuple(
                    x.strip()
                    for x in single_form_value(form, "countries", required=False).split(",")
                    if x.strip()
                ),
                languages=tuple(
                    x.strip()
                    for x in single_form_value(form, "languages", required=False).split(",")
                    if x.strip()
                ),
                retention_hours=int(single_form_value(form, "retention_hours")),
                max_episodes=int(single_form_value(form, "max_episodes")),
                min_duration_seconds=int(single_form_value(form, "min_seconds")),
                max_duration_seconds=int(single_form_value(form, "max_seconds")),
                duration_exceptions=tuple(parse_exception(e) for e in raw),
                hidden=form.get("hidden") == ["1"],
            )

    def _serve_configuration_export(self, query: str, fragment: str) -> None:
        if self._require_admin() is None:
            return
        if query or fragment:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid configuration export request")
            return
        synchronization = self.configuration_synchronization
        if synchronization is None:
            self._source_error(
                HTTPStatus.SERVICE_UNAVAILABLE, "Configuration export is unavailable"
            )
            return
        try:
            payload = export_configuration(self.data_dir, synchronization)
        except ConfigurationExportError as exc:
            self._source_error(HTTPStatus.CONFLICT, str(exc))
            return
        self._reply(
            HTTPStatus.OK,
            payload,
            content_type="application/zip",
            extra_headers={"Content-Disposition": 'attachment; filename="configuration-v1.zip"'},
        )

    def _serve_owner_inventory(self, query: str, fragment: str) -> None:
        if self._require_admin() is None:
            return
        if query or fragment:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid owner inventory export request")
            return
        synchronization = self.configuration_synchronization
        if synchronization is None:
            self._source_error(HTTPStatus.SERVICE_UNAVAILABLE, "Owner export is unavailable")
            return
        try:
            payload = export_owner_inventory(self.data_dir, synchronization)
        except OwnerExportError as exc:
            self._source_error(HTTPStatus.CONFLICT, str(exc))
            return
        self._reply(
            HTTPStatus.OK,
            payload,
            content_type="application/json; charset=utf-8",
            extra_headers={"Content-Disposition": 'attachment; filename="owner-inventory-v1.json"'},
        )

    def _playlist_export_service(self) -> PlaylistExportService:
        if self.configuration_synchronization is None:
            raise PlaylistExportError("Playlist export is unavailable")
        store = (
            self.managed_admin_service.store
            if self.managed_admin_service
            else open_managed_state_store_readonly(self.data_dir)
        )
        return PlaylistExportService(
            store, self.configuration_synchronization, PortableCoverLoader(self.data_dir)
        )

    def _serve_portable_playlist(self, path: str, query: str) -> None:
        security = self._require_admin()
        if security is None:
            return
        try:
            if len(query) > 512 or urllib.parse.urlsplit(self.path).fragment:
                raise ValueError
            if path == "/admin/playlists/export-all.zip":
                if query:
                    raise ValueError
                if self.configuration_synchronization is None:
                    raise PlaylistExportError("Playlist export is unavailable")
                if self.managed_admin_service is None:
                    payload = PlaylistExportService.export_all_readonly(
                        self.data_dir, self.configuration_synchronization
                    )
                else:
                    payload = self._playlist_export_service().export_all()
                self._reply(
                    HTTPStatus.OK,
                    payload,
                    content_type="application/zip",
                    extra_headers={
                        "Content-Disposition": 'attachment; filename="playlists-v3-collection.zip"'
                    },
                )
                return
            values = urllib.parse.parse_qs(
                query,
                strict_parsing=True,
                keep_blank_values=True,
                max_num_fields=3,
                errors="strict",
            )
            if set(values) not in ({"kind", "id"}, {"kind", "id", "version"}):
                raise ValueError
            if any(len(v) != 1 for v in values.values()):
                raise ValueError
            if "version" in values and not path.endswith("export.zip"):
                raise ValueError
            version_value = values.get("version", ["3"])[0]
            if version_value != "3":
                self._source_error(HTTPStatus.BAD_REQUEST, "Only playlist ZIP v3 is supported")
                return
            version = 3
            kind, object_id = values["kind"][0], values["id"][0]
            service = self._playlist_export_service()
            if path.endswith("export.zip"):
                identity, payload = service.export(kind, object_id, version=version)
                self._reply(
                    HTTPStatus.OK,
                    payload,
                    content_type="application/zip",
                    extra_headers={
                        "Content-Disposition": (
                            f'attachment; filename="playlist-{identity}-v{version}.zip"'
                        )
                    },
                )
            else:
                fingerprint, schema, existing_identity = service.preparation(kind, object_id)
                self._reply(
                    HTTPStatus.OK,
                    render_identity_confirmation(
                        kind,
                        object_id,
                        fingerprint,
                        schema,
                        existing_identity,
                        security.issue_csrf_token(),
                    ),
                )
        except PlaylistExportError as exc:
            self._source_error(HTTPStatus.CONFLICT, str(exc))
        except MigratedCoverError:
            self._source_error(
                HTTPStatus.SERVICE_UNAVAILABLE, "Persisted artwork storage is unavailable"
            )
        except ManagedStateError, PortableSourceError, CustomCoverAssetError, OSError:
            self._source_error(
                HTTPStatus.CONFLICT, "Playlist configuration or selected cover is unavailable"
            )
        except ValueError:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid playlist export selection")

    def _prepare_portable_playlist(self) -> None:
        security = self._require_admin()
        if security is None:
            return
        try:
            parsed = urllib.parse.urlsplit(self.path)
            lengths = self.headers.get_all("Content-Length", [])
            if (
                parsed.query
                or parsed.fragment
                or self.headers.get_all("Transfer-Encoding")
                or len(lengths) != 1
                or not re.fullmatch(r"[0-9]{1,4}", lengths[0])
                or not 0 < int(lengths[0]) <= 4096
            ):
                raise ValueError
            form = self._read_form()
            token = single_form_value(form, "csrf_token")
            if not security.consume_csrf_token(token):
                self._source_error(HTTPStatus.FORBIDDEN, "Administration form validation failed")
                return
            if (
                set(form) - {"csrf_token", "kind", "id", "fingerprint", "confirm", "ack_v9"}
                or single_form_value(form, "confirm") != "yes"
            ):
                raise ValueError
            kind, object_id = single_form_value(form, "kind"), single_form_value(form, "id")
            ack = single_form_value(form, "ack_v9") if "ack_v9" in form else ""
            if ack not in {"", "yes"}:
                raise ValueError
            identity = self._playlist_export_service().prepare(
                kind, object_id, single_form_value(form, "fingerprint"), acknowledge_v9=ack == "yes"
            )
            self._reply(
                HTTPStatus.OK,
                render_identity_confirmation(
                    kind, object_id, "", 9, identity, security.issue_csrf_token()
                ),
            )
        except PlaylistExportError as exc:
            self._source_error(HTTPStatus.CONFLICT, str(exc))
        except MigratedCoverError:
            self._source_error(
                HTTPStatus.SERVICE_UNAVAILABLE, "Persisted artwork storage is unavailable"
            )
        except ManagedStateError, OSError:
            self._source_error(HTTPStatus.CONFLICT, "Playlist identity preparation is unavailable")
        except ValueError:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid identity confirmation")

    def _source_error(self, status: HTTPStatus, message: str) -> None:
        self._reply(status, tr(message).encode("utf-8"), content_type="text/plain; charset=utf-8")

    def _source_import_service(self, *, readonly: bool = False) -> SourceImportService:
        synchronization = self.configuration_synchronization
        if synchronization is None:
            raise SourceImportError("Source import is unavailable")
        service = self.managed_admin_service
        if service is not None:
            store = service.store
        elif readonly:
            store = open_managed_state_store_readonly(self.data_dir)
        else:
            store = open_managed_state_store(self.data_dir)
        provisioning = (
            service.provisioning_journal
            if service is not None
            else ProvisioningJournal(store.path.with_name(MANAGED_PROVISIONING_FILENAME))
        )
        return SourceImportService(store, synchronization, provisioning)

    def _handle_source_import(self, path: str) -> None:
        security = self._require_admin()
        if security is None:
            return
        if self.configuration_synchronization is None:
            self._source_error(HTTPStatus.SERVICE_UNAVAILABLE, "Source import is unavailable")
            return
        try:
            parsed = urllib.parse.urlsplit(self.path)
            if parsed.query or parsed.fragment or self.headers.get_all("Transfer-Encoding"):
                raise ValueError("Invalid import request")
            lengths = self.headers.get_all("Content-Length", [])
            types = self.headers.get_all("Content-Type", [])
            if len(lengths) != 1 or len(types) != 1 or not re.fullmatch(r"[0-9]{1,9}", lengths[0]):
                raise ValueError("Invalid import request headers")
            is_preview = path.endswith("/preview")
            limit = MAX_SOURCE_IMPORT_MULTIPART_BYTES if is_preview else 4096
            length = int(lengths[0])
            if not 0 < length <= limit:
                self.close_connection = True
                self._source_error(
                    HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Source import request is too large"
                )
                return
            service = self._source_import_service(readonly=is_preview)
            if is_preview:
                body = self.rfile.read(length)
                if len(body) != length:
                    raise ValueError("Incomplete source upload")
                token, document = parse_source_import_upload(types[0], body)
                if not security.consume_csrf_token(token):
                    self._source_error(
                        HTTPStatus.FORBIDDEN, "Administration form validation failed"
                    )
                    return
                preview = service.preview(document)
                staged = security.stage_source_import(document, preview.fingerprint)
                self._reply(
                    HTTPStatus.OK,
                    render_source_import_preview(
                        preview,
                        preview_id=staged.preview_id,
                        csrf_token=security.issue_csrf_token(),
                        lan_mode=self._is_lan_admin_mode(),
                    ),
                )
                return
            form = self._read_form()
            token = single_form_value(form, "csrf_token")
            if re.fullmatch(
                r"[A-Za-z0-9_-]{20,128}", token
            ) is None or not security.consume_csrf_token(token):
                self._source_error(HTTPStatus.FORBIDDEN, "Administration form validation failed")
                return
            # Only decisions are client supplied. The original bytes and fingerprint
            # live exclusively in this authenticated session's bounded context.
            preview_id = single_form_value(form, "preview_id")
            if re.fullmatch(r"[A-Za-z0-9_-]{20,128}", preview_id) is None:
                raise ValueError("Invalid preview reference")
            for name, values in form.items():
                if len(values) != 1 or (
                    name not in {"csrf_token", "preview_id", "action", "confirm", "ack_v8"}
                    and re.fullmatch(r"decision_(?:0|[1-9][0-9]?)", name) is None
                ):
                    raise ValueError("Invalid import confirmation fields")
            action = single_form_value(form, "action")
            if action not in {"apply", "cancel"}:
                raise ValueError("Invalid import action")
            context = security.take_source_import(preview_id)
            if context is None:
                self._source_error(
                    HTTPStatus.CONFLICT, "Preview expired or unavailable. Upload a new preview."
                )
                return
            decisions = {
                int(name.removeprefix("decision_")): values[0]
                for name, values in form.items()
                if name.startswith("decision_")
            }
            if any(value not in {"keep_local", "cancel"} for value in decisions.values()):
                raise ValueError("Invalid conflict decision")
            if action == "cancel" or "cancel" in decisions.values():
                self._reply(
                    HTTPStatus.OK,
                    render_source_import_result(None, lan_mode=self._is_lan_admin_mode()),
                )
                return
            if form.get("confirm") != ["1"] or form.get("ack_v8", ["0"]) not in (["0"], ["1"]):
                raise ValueError("Explicit import confirmation is required")
            result = service.apply(
                context.document,
                context.fingerprint,
                keep_local=frozenset(decisions),
                confirm_v8=form.get("ack_v8") == ["1"],
            )
            self._reply(
                HTTPStatus.OK,
                render_source_import_result(result, lan_mode=self._is_lan_admin_mode()),
            )
        except StaleSourceImport as exc:
            self._source_error(HTTPStatus.CONFLICT, str(exc))
        except SourceImportWriteError as exc:
            self._source_error(HTTPStatus.SERVICE_UNAVAILABLE, str(exc))
        except UnsupportedSourceCapability:
            self._source_error(
                HTTPStatus.UNPROCESSABLE_ENTITY,
                "Source capability is unsupported. Nothing was imported.",
            )
        except PortableSourceError:
            self._source_error(
                HTTPStatus.BAD_REQUEST, "Invalid portable source JSON. Nothing was imported."
            )
        except SourceImportError as exc:
            self._source_error(HTTPStatus.CONFLICT, str(exc))
        except ManagedStateError, ProvisioningJournalError, OSError:
            self._source_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                "Source configuration is unavailable. No import was confirmed.",
            )
        except SourceImportCapacityError as exc:
            self._source_error(HTTPStatus.SERVICE_UNAVAILABLE, str(exc))
        except ValueError:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid source import request")

    def _serve_source_preset(self, query: str) -> None:
        """Serve a static preset JSON download without reading installation state."""
        if self._require_admin() is None:
            return
        try:
            values = urllib.parse.parse_qs(
                query, keep_blank_values=True, strict_parsing=True, max_num_fields=1
            )
            if set(values) != {"source_id"} or len(values["source_id"]) != 1:
                raise ValueError("Invalid preset selection")
            source_id = values["source_id"][0]
            if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", source_id) is None:
                raise ValueError("Invalid preset selection")
            preset = next(source for source in BUILTIN_CATALOG.sources if source.id == source_id)
            payload = export_sources((preset,), built_in_ids=(preset.id,))
        except ValueError, StopIteration, PortableSourceError:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid source preset")
            return
        self._reply(
            HTTPStatus.OK,
            payload,
            content_type="application/json",
            extra_headers={
                "Content-Disposition": f'attachment; filename="preset-{source_id}.json"'
            },
        )

    def _serve_source_configuration(self, query: str) -> None:
        if self._require_admin() is None:
            return
        service = self.managed_admin_service
        synchronization = self.configuration_synchronization
        if synchronization is None:
            self._source_error(HTTPStatus.SERVICE_UNAVAILABLE, "Source export is unavailable")
            return
        try:
            if len(query) > 512:
                raise ValueError
            values = urllib.parse.parse_qs(
                query,
                keep_blank_values=True,
                strict_parsing=True,
                max_num_fields=1,
                encoding="utf-8",
                errors="strict",
            )
            source_id = None
            if query:
                if set(values) != {"source_id"} or len(values["source_id"]) != 1:
                    raise ValueError
                source_id = values["source_id"][0]
                if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", source_id) is None:
                    raise ValueError
        except ValueError:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid source export selection")
            return
        try:
            store = (
                service.store
                if service is not None
                else open_managed_state_store_readonly(self.data_dir)
            )
            payload = export_source_configuration(
                store,
                synchronization,
                catalog=service.catalog if service is not None else store.catalog,
                source_id=source_id,
            )
        except SourceMutationError:
            self._source_error(HTTPStatus.NOT_FOUND, "Configured source not found")
            return
        except NoSourcesToExportError:
            self._source_error(HTTPStatus.CONFLICT, "No sources are available to export")
            return
        except ManagedStateError, PortableSourceError, OSError:
            self._source_error(HTTPStatus.INTERNAL_SERVER_ERROR, "Source export is unavailable")
            return
        filename = "sources-v1.json" if source_id is None else f"source-{source_id}-v1.json"
        self._reply(
            HTTPStatus.OK,
            payload,
            content_type="application/json",
            extra_headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    def _serve_source_new(self) -> None:
        security = self._require_admin()
        if security is None:
            return
        if self.source_admin_service is None:
            self._source_error(HTTPStatus.NOT_FOUND, "Not found")
            return
        self._reply(
            HTTPStatus.OK,
            render_new_source_page(
                csrf_token=security.issue_csrf_token(), lan_mode=self._is_lan_admin_mode()
            ),
        )

    def _serve_source_edit(self, query: str) -> None:
        security = self._require_admin()
        if security is None:
            return
        service = self.source_admin_service
        if service is None:
            self._source_error(HTTPStatus.NOT_FOUND, "Not found")
            return
        values = urllib.parse.parse_qs(query, keep_blank_values=True)
        if set(values) != {"source_id"} or len(values["source_id"]) != 1:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid source ID")
            return
        try:
            source_id = values["source_id"][0]
            # A JSON/ZIP owner import can update the durable catalog through a
            # different service instance. Refresh before choosing owner vs overlay.
            state = service.snapshot()
            if source_id in {item.id for item in service.catalog.sources} and not isinstance(
                service.store, ForwardOnlyManagedStateStore
            ):
                builtin = service.get_builtin_source(source_id)
                self._reply(
                    HTTPStatus.OK,
                    render_builtin_public_release_page(
                        builtin,
                        csrf_token=security.issue_csrf_token(),
                        lan_mode=self._is_lan_admin_mode(),
                    ),
                )
                return
            source = (
                service.get_owned_source(source_id)
                if source_id in {item.id for item in service.catalog.sources}
                else service.get_custom_source(source_id)
            )
        except SourceMutationError:
            self._source_error(HTTPStatus.NOT_FOUND, "Custom source not found")
            return
        except ManagedStateError, OSError:
            self._source_error(
                HTTPStatus.INTERNAL_SERVER_ERROR, "Managed source state is unavailable"
            )
            return
        self._reply(
            HTTPStatus.OK,
            render_edit_source_page(
                source,
                used_by=tuple(
                    playlist.display_name
                    for playlist in state.playlists
                    if source.id in playlist.source_ids
                ),
                csrf_token=security.issue_csrf_token(),
                lan_mode=self._is_lan_admin_mode(),
            ),
        )

    def _serve_source_delete(self, query: str) -> None:
        security = self._require_admin()
        if security is None:
            return
        service = self.source_admin_service
        if service is None:
            self._source_error(HTTPStatus.NOT_FOUND, "Not found")
            return
        values = urllib.parse.parse_qs(query, keep_blank_values=True)
        if set(values) != {"source_id"} or len(values["source_id"]) != 1:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid source ID")
            return
        try:
            source, used_by, pending = service.deletion_references(values["source_id"][0])
        except SourceMutationError:
            self._source_error(HTTPStatus.NOT_FOUND, "Custom source not found")
            return
        except ManagedStateError, ProvisioningJournalError, OSError:
            self._source_error(HTTPStatus.INTERNAL_SERVER_ERROR, "Source state is unavailable")
            return
        self._reply(
            HTTPStatus.OK,
            render_delete_source_page(
                source,
                used_by=used_by,
                pending=pending,
                csrf_token=security.issue_csrf_token(),
                lan_mode=self._is_lan_admin_mode(),
            ),
        )

    def _handle_source_delete(self) -> None:
        security = self._require_admin()
        if security is None:
            return
        service = self.source_admin_service
        if service is None:
            self._source_error(HTTPStatus.SERVICE_UNAVAILABLE, "Source deletion is unavailable")
            return
        try:
            form = self._read_form()
        except ValueError:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid source form")
            return
        tokens = form.get("csrf_token", [])
        if len(tokens) != 1 or not security.consume_csrf_token(tokens[0]):
            self._source_error(HTTPStatus.FORBIDDEN, "Administration form validation failed")
            return
        try:
            if set(form) != {"csrf_token", "source_id"}:
                raise ValueError
            source_id = single_form_value(form, "source_id")
            configured = service.delete(source_id)
        except EngineCycleBusyError:
            self._source_error(HTTPStatus.CONFLICT, "Engine cycle is active; retry shortly")
            return
        except SourceReferencedError:
            self._source_error(HTTPStatus.CONFLICT, "Unassign source before deletion")
            return
        except SourceMutationError:
            self._source_error(HTTPStatus.CONFLICT, "Custom source is unavailable")
            return
        except ManagedStateError, ProvisioningJournalError, PersistenceError, OSError, RuntimeError:
            self._source_error(HTTPStatus.INTERNAL_SERVER_ERROR, "Source deletion is unavailable")
            return
        except ValueError:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid source form")
            return
        lifecycle = self.engine_lifecycle
        if lifecycle is not None:
            lifecycle.reconcile(configured=configured)
        self._admin_diagnostics().emit(
            occurred_at=datetime.now(UTC),
            severity=DiagnosticSeverity.INFO,
            component="admin",
            event_name="admin_source_deleted",
            source_id=source_id,
            details={
                "operation": "source_configuration",
                "outcome": "applied",
                "next_state": "deleted",
            },
        )
        self._reply(
            HTTPStatus.SEE_OTHER,
            b"",
            extra_headers={"Location": "/admin/sources?notice=source-deleted"},
        )

    def _handle_retired_source_cleanup(self) -> None:
        """Retry local source journal cleanup only for a durably retired owner ID."""
        security = self._require_admin()
        if security is None:
            return
        service = self.source_admin_service
        if service is None:
            self._source_error(HTTPStatus.SERVICE_UNAVAILABLE, "Source cleanup is unavailable")
            return
        try:
            form = self._read_form()
            if set(form) not in (
                {"csrf_token", "source_id"},
                {"csrf_token", "source_id", "retired_page"},
            ):
                raise ValueError("Invalid retired source cleanup fields")
            page_text = single_form_value(form, "retired_page") if "retired_page" in form else "1"
            if re.fullmatch(r"[1-9][0-9]{0,3}", page_text) is None:
                raise ValueError("Invalid retired source page")
            token = single_form_value(form, "csrf_token")
            if not security.consume_csrf_token(token):
                self._source_error(HTTPStatus.FORBIDDEN, "Administration form validation failed")
                return
            source_id = single_form_value(form, "source_id")
            service.retry_retired_source_cleanup(source_id)
        except EngineCycleBusyError:
            self._source_error(HTTPStatus.CONFLICT, "Engine cycle is active; retry shortly")
            return
        except SourceMutationError:
            self._source_error(HTTPStatus.CONFLICT, "Source ID is not retired")
            return
        except ManagedStateError, PersistenceError, OSError, RuntimeError:
            self._source_error(HTTPStatus.INTERNAL_SERVER_ERROR, "Retired source cleanup failed")
            return
        except ValueError:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid source cleanup request")
            return
        self._admin_diagnostics().emit(
            occurred_at=datetime.now(UTC),
            severity=DiagnosticSeverity.INFO,
            component="admin",
            event_name="admin_retired_source_cleanup",
            source_id=source_id,
            details={"operation": "source_runtime_cleanup", "outcome": "applied"},
        )
        self._reply(
            HTTPStatus.SEE_OTHER,
            b"",
            extra_headers={
                "Location": f"/admin/sources?notice=retired-cleanup&retired_page={page_text}"
            },
        )

    def _handle_source_mutation(self, path: str) -> None:
        security = self._require_admin()
        if security is None:
            return
        service = self.source_admin_service
        if service is None:
            self._source_error(
                HTTPStatus.SERVICE_UNAVAILABLE, "Source administration is unavailable"
            )
            return
        try:
            form = self._read_form()
        except ValueError:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid source form")
            return
        tokens = form.get("csrf_token", [])
        if len(tokens) != 1 or not security.consume_csrf_token(tokens[0]):
            self._source_error(HTTPStatus.FORBIDDEN, "Administration form validation failed")
            return
        try:
            allowed = (
                {
                    "csrf_token",
                    "source_id",
                    "display_name",
                    "origin_kind",
                    "origin_code",
                    "language",
                    "editorial_scope",
                }
                if path == "/admin/sources/update"
                else {"csrf_token", "source_id", "public_release_mode"}
                if path == "/admin/sources/public-release-mode"
                else {"csrf_token", "source_id", "enabled"}
            )
            if path == "/admin/sources/update":
                allowed.update(
                    name for name in ("temporal_strategy", "public_release_mode") if name in form
                )
            if set(form) != allowed:
                raise ValueError("Invalid source form")
            values = {name: single_form_value(form, name) for name in allowed - {"csrf_token"}}
            if path == "/admin/sources/public-release-mode":
                builtin_updated, configured = service.update_builtin_public_release_mode(
                    values["source_id"], values["public_release_mode"]
                )
                updated_id = builtin_updated.id
                event_name, next_state, notice = "admin_source_updated", "updated", "source-updated"
            elif path == "/admin/sources/update":
                updated, configured = service.update_metadata(
                    values["source_id"],
                    display_name=values["display_name"],
                    origin_kind=values["origin_kind"],
                    origin_code=values["origin_code"],
                    language=values["language"],
                    editorial_scope=values["editorial_scope"],
                    temporal_strategy=values.get("temporal_strategy"),
                    public_release_mode=values.get("public_release_mode"),
                )
                event_name, next_state, notice = (
                    "admin_source_updated",
                    "updated",
                    "source-updated",
                )
            else:
                if values["enabled"] not in {"0", "1"}:
                    raise ValueError("Invalid source state")
                enabled = values["enabled"] == "1"
                updated, configured = service.set_enabled(values["source_id"], enabled)
                next_state = "enabled" if enabled else "disabled"
                event_name, notice = f"admin_source_{next_state}", f"source-{next_state}"
        except SourceDisableError as exc:
            self._source_error(HTTPStatus.CONFLICT, str(exc))
            return
        except SourceMutationError:
            self._source_error(HTTPStatus.CONFLICT, "Custom source is unavailable or not editable")
            return
        except ManagedStateError, OSError:
            self._source_error(
                HTTPStatus.INTERNAL_SERVER_ERROR, "Managed source state is unavailable"
            )
            return
        except ValueError:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid source metadata or form")
            return
        if path != "/admin/sources/public-release-mode":
            updated_id = updated.id
        lifecycle = self.engine_lifecycle
        if lifecycle is not None:
            lifecycle.reconcile(configured=configured)
        self._admin_diagnostics().emit(
            occurred_at=datetime.now(UTC),
            severity=DiagnosticSeverity.INFO,
            component="admin",
            event_name=event_name,
            source_id=str(updated_id),
            details={
                "operation": "source_configuration",
                "outcome": "applied",
                "next_state": next_state,
            },
        )
        self._reply(
            HTTPStatus.SEE_OTHER,
            b"",
            extra_headers={"Location": f"/admin/sources?notice={notice}"},
        )

    def _serve_source_report(self) -> None:
        security = self._require_admin()
        if security is None:
            return
        context = security.source_inspection()
        if context is None:
            self._source_error(HTTPStatus.NOT_FOUND, "No active inspection report")
            return
        self._reply(
            HTTPStatus.OK,
            context.report_json,
            content_type="application/json; charset=utf-8",
            extra_headers={
                "Content-Disposition": (
                    f'attachment; filename="source-inspection-{context.spotify_show_id}.json"'
                )
            },
        )

    def _audit_job_parameters(self, query: str) -> str | None:
        values = urllib.parse.parse_qs(query, keep_blank_values=True)
        if set(values) != {"job"} or len(values["job"]) != 1:
            return None
        job_id = values["job"][0]
        if (
            not 12 <= len(job_id) <= 64
            or not job_id.isascii()
            or not all(character.isalnum() or character in "-_" for character in job_id)
        ):
            return None
        return job_id

    def _serve_audit_job(self, query: str, *, download: bool) -> None:
        security = self._require_admin()
        if security is None:
            return
        job_id = self._audit_job_parameters(query)
        jobs = self.source_audit_jobs
        job = jobs.get(job_id) if jobs is not None and job_id is not None else None
        if job is None:
            self._source_error(HTTPStatus.NOT_FOUND, "Audit job not found or expired")
            return
        if download:
            if job.status != "succeeded" or job.payload is None or job.filename is None:
                self._source_error(HTTPStatus.CONFLICT, "Audit ZIP is not ready")
                return
            self._reply(
                HTTPStatus.OK,
                job.payload,
                content_type="application/zip",
                extra_headers={"Content-Disposition": f'attachment; filename="{job.filename}"'},
            )
            return
        state = html.escape(job.status)
        progress = tr_html(
            "Completed {completed} of {total} sources. The rest of Admin remains available.",
            completed=job.completed,
            total=job.total,
        )
        finished = job.status != "running"
        details = (
            f'<p><a class="button button-primary" '
            f'href="/admin/sources/audits/download?job={job_id}">'
            f"{tr_html('Download sanitized ZIP')}</a></p>"
            if job.status == "succeeded"
            else f"<p>{tr_html(job.error or 'Awaiting next source result')}</p>"
        )
        csrf = html.escape(security.issue_csrf_token(), quote=True)
        cancel = (
            f'<form method="post" action="/admin/sources/audits/cancel">'
            f'<input type="hidden" name="csrf_token" value="{csrf}">'
            f'<input type="hidden" name="job" value="{job_id}">'
            '<button class="button" type="submit">'
            f"{tr_html('Cancel after current source')}</button></form>"
            if not finished
            else ""
        )
        body = (
            '<section class="section admin-section">'
            f"<h2>{tr_html('Source audit export')}</h2>"
            f"<p>{tr_html('Status')}: <strong>{state}</strong>. {progress}</p>"
            + details
            + cancel
            + f'<p><a href="/admin/sources">{tr_html("Back to sources")}</a></p></section>'
        )
        self._reply(
            HTTPStatus.OK,
            render_admin_shell(
                title="Source audit export",
                active_tab="sources",
                intro="Read-only background source inspection.",
                body_html=body,
            ),
            extra_headers={"Refresh": "3"} if not finished else None,
        )

    def _handle_audit_job_cancel(self) -> None:
        security = self._require_admin()
        if security is None:
            return
        try:
            form = self._read_form()
        except ValueError:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid audit cancellation form")
            return
        tokens = form.get("csrf_token", [])
        if len(tokens) != 1 or not security.consume_csrf_token(tokens[0]):
            self._source_error(HTTPStatus.FORBIDDEN, "Administration form validation failed")
            return
        if set(form) != {"csrf_token", "job"} or len(form["job"]) != 1:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid audit cancellation form")
            return
        job_id = self._audit_job_parameters(urllib.parse.urlencode({"job": form["job"][0]}))
        jobs = self.source_audit_jobs
        if job_id is None or jobs is None or not jobs.cancel(job_id):
            self._source_error(HTTPStatus.NOT_FOUND, "Audit job not found")
            return
        self._reply(
            HTTPStatus.SEE_OTHER,
            b"",
            extra_headers={"Location": f"/admin/sources/audits/status?job={job_id}"},
        )

    def _handle_source_audit_export(self) -> None:
        security = self._require_admin()
        if security is None:
            return
        service = self.source_admin_service
        jobs = self.source_audit_jobs
        if service is None or jobs is None:
            self._source_error(HTTPStatus.SERVICE_UNAVAILABLE, "Source audit is unavailable")
            return
        try:
            form = self._read_form()
        except ValueError:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid source audit export form")
            return
        tokens = form.get("csrf_token", [])
        if len(tokens) != 1 or not security.consume_csrf_token(tokens[0]):
            self._source_error(HTTPStatus.FORBIDDEN, "Administration form validation failed")
            return
        if set(form) != {"csrf_token"}:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid source audit export form")
            return
        diagnostics = self._admin_diagnostics()

        def on_event(event: str, completed: int, total: int) -> None:
            diagnostics.emit(
                occurred_at=datetime.now(UTC),
                severity=(
                    DiagnosticSeverity.WARNING
                    if event in {"failed", "cancelled"}
                    else DiagnosticSeverity.INFO
                ),
                component="admin",
                event_name=f"admin_source_audit_{event}",
                details={
                    "operation": "audit_export",
                    "completed_sources": completed,
                    "total_sources": total,
                },
            )

        try:
            job_id = jobs.start(service, build_revision=self.build_revision, on_event=on_event)
        except AuditJobBusyError:
            self._source_error(HTTPStatus.CONFLICT, "A source audit is already running")
            return
        self._reply(
            HTTPStatus.SEE_OTHER,
            b"",
            extra_headers={"Location": f"/admin/sources/audits/status?job={job_id}"},
        )

    def _handle_source_audit(self) -> None:
        security = self._require_admin()
        if security is None:
            return
        service = self.source_admin_service
        if service is None:
            self._source_error(HTTPStatus.SERVICE_UNAVAILABLE, "Source audit is unavailable")
            return
        try:
            form = self._read_form()
        except ValueError:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid source form")
            return
        tokens = form.get("csrf_token", [])
        if len(tokens) != 1 or not security.consume_csrf_token(tokens[0]):
            self._source_error(HTTPStatus.FORBIDDEN, "Administration form validation failed")
            return
        security.set_source_inspection(None)
        try:
            if set(form) != {"csrf_token", "source_id"}:
                raise ValueError
            report = service.audit(single_form_value(form, "source_id"))
            context = SourceInspectionContext(
                report.spotify_show_id,
                str(report.parser_id),
                report.collection_filter_id,
                serialize_source_inspection(report),
                purpose="configured",
            )
            payload = render_source_review_page(
                report,
                csrf_token=security.issue_csrf_token(),
                lan_mode=self._is_lan_admin_mode(),
                audit=True,
            )
            security.set_source_inspection(context)
            self._reply(HTTPStatus.OK, payload)
        except SourceMutationError:
            self._source_error(HTTPStatus.NOT_FOUND, "Configured source not found")
        except SourceInspectionError as exc:
            status = (
                HTTPStatus.INTERNAL_SERVER_ERROR
                if exc.failure is InspectionFailure.CONFIGURATION
                else HTTPStatus.BAD_GATEWAY
                if exc.failure is InspectionFailure.MALFORMED_RESPONSE
                else HTTPStatus.SERVICE_UNAVAILABLE
            )
            self._source_error(status, str(exc))
        except ManagedStateError, OSError:
            self._source_error(HTTPStatus.INTERNAL_SERVER_ERROR, "Source state is unavailable")
        except ValueError:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid source form")

    def _handle_source_post(self, path: str) -> None:
        security = self._require_admin()
        if security is None:
            return
        service = self.source_admin_service
        if service is None:
            self._source_error(
                HTTPStatus.SERVICE_UNAVAILABLE, "Source administration is unavailable"
            )
            return
        try:
            form = self._read_form()
        except ValueError:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid source form")
            return
        csrf_values = form.get("csrf_token", [])
        if len(csrf_values) != 1 or not security.consume_csrf_token(csrf_values[0]):
            self._source_error(HTTPStatus.FORBIDDEN, "Administration form validation failed")
            return
        if path == "/admin/sources/inspect":
            security.set_source_inspection(None)
        try:
            allowed = (
                {"csrf_token", "locator"}
                if path == "/admin/sources/inspect"
                else {
                    "csrf_token",
                    "spotify_show_id",
                    "display_name",
                    "origin_kind",
                    "origin_code",
                    "language",
                    "editorial_scope",
                    "timezone",
                    "parser_id",
                    "collection_filter_id",
                }
            )
            if path != "/admin/sources/inspect":
                allowed.update(
                    name for name in ("temporal_strategy", "public_release_mode") if name in form
                )
            if set(form) != allowed:
                raise ValueError("Invalid source form fields")
            if path == "/admin/sources/inspect":
                report = service.inspect(
                    single_form_value(form, "locator"),
                    parser_id=ParserId("release_date_title"),
                    collection_filter_id=None,
                )
                context = SourceInspectionContext(
                    report.spotify_show_id,
                    str(report.parser_id),
                    report.collection_filter_id,
                    serialize_source_inspection(report),
                )
                payload = render_source_review_page(
                    report,
                    csrf_token=security.issue_csrf_token(),
                    lan_mode=self._is_lan_admin_mode(),
                )
                security.set_source_inspection(context)
                self._reply(HTTPStatus.OK, payload)
                return

            values = {name: single_form_value(form, name) for name in allowed - {"csrf_token"}}
            reviewed = security.source_inspection()
            if reviewed is None or reviewed.purpose != "candidate":
                raise ValueError("Inspect this source before creating it")
            filter_id = values["collection_filter_id"] or None
            if (
                values["spotify_show_id"] != reviewed.spotify_show_id
                or values["parser_id"] != reviewed.parser_id
                or filter_id != reviewed.collection_filter_id
            ):
                raise ValueError("Source review no longer matches the inspected show")
            source = service.validate_new_source(
                show_id=values["spotify_show_id"],
                display_name=values["display_name"],
                origin_kind=values["origin_kind"],
                origin_code=values["origin_code"],
                language=values["language"],
                editorial_scope=values["editorial_scope"],
                timezone=values["timezone"],
                parser_id=values["parser_id"],
                collection_filter_id=filter_id,
                temporal_strategy=values.get("temporal_strategy", "auto"),
                public_release_mode=values.get("public_release_mode", "instant"),
            )
            service.create(source)
            security.set_source_inspection(None)
            self._reply(
                HTTPStatus.SEE_OTHER,
                b"",
                extra_headers={"Location": "/admin/sources?notice=source-added"},
            )
        except SourceIntakeError as exc:
            status = (
                HTTPStatus.CONFLICT
                if exc.failure is SourceIntakeFailure.DUPLICATE_SHOW
                else HTTPStatus.BAD_REQUEST
                if exc.failure
                in {
                    SourceIntakeFailure.INVALID_LOCATOR,
                    SourceIntakeFailure.STRATEGY,
                    SourceIntakeFailure.PROVIDER_REJECTION,
                }
                else HTTPStatus.UNPROCESSABLE_ENTITY
                if exc.failure
                in {
                    SourceIntakeFailure.INSUFFICIENT_COVERAGE,
                    SourceIntakeFailure.NO_USABLE_EPISODES,
                }
                else HTTPStatus.BAD_GATEWAY
                if exc.failure is SourceIntakeFailure.MALFORMED_RESPONSE
                else HTTPStatus.INTERNAL_SERVER_ERROR
                if exc.failure is SourceIntakeFailure.CONFIGURATION
                else HTTPStatus.SERVICE_UNAVAILABLE
            )
            self._source_error(status, str(exc))
        except ManagedStateError, OSError:
            self._source_error(
                HTTPStatus.INTERNAL_SERVER_ERROR, "Managed source state is unavailable"
            )
        except ValueError:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid source classification or review")

    def _activate_managed_playlist(
        self,
        service: ManagedAdminService,
        form: Mapping[str, list[str]],
    ) -> str:
        confirm_imported_new = form.get("confirm_imported_new") == ["1"]
        service.check_activation_allowed(
            single_form_value(form, "template_id"),
            confirm_imported_new=confirm_imported_new,
        )
        auth = self.managed_admin_auth
        if auth is None:
            raise ManagedAdminError("Spotify authorization is required to create a playlist")
        access_token = auth.get_access_token()
        managed = service.activate(
            template_id=single_form_value(form, "template_id"),
            display_name=single_form_value(form, "display_name"),
            description=single_form_value(form, "description", required=False),
            cover_id=single_form_value(form, "cover_id"),
            source_ids=form.get("source_id", []),
            access_token=access_token,
            min_duration_minutes=duration_minutes_from_form(form, "min"),
            max_duration_minutes=duration_minutes_from_form(form, "max"),
            confirm_imported_new=confirm_imported_new,
        )
        return str(managed.id)

    def _update_managed_playlist(
        self,
        service: ManagedAdminService,
        form: Mapping[str, list[str]],
    ) -> tuple[str, bool]:
        playlist_id = playlist_id_from_form(form)
        name = single_form_value(form, "display_name")
        description = single_form_value(form, "description", required=False)
        cover_id = single_form_value(form, "cover_id")
        enabled_values = form.get("enabled", [])
        if enabled_values not in ([], ["1"]):
            raise ValueError("enabled must be omitted or set exactly once")
        enabled = bool(enabled_values)

        # Save is a local managed-state operation. Spotify metadata and cover are intentionally
        # synchronized only by the separate explicit action, so a disconnected/400 provider
        # cannot block source, duration, enable or desired-metadata changes.
        updated = service.update(
            playlist_id,
            display_name=name,
            description=description,
            cover_id=cover_id,
            source_ids=form.get("source_id", []),
            enabled=enabled,
            access_token=None,
            min_duration_minutes=duration_minutes_from_form(form, "min"),
            max_duration_minutes=duration_minutes_from_form(form, "max"),
        )
        return str(updated.id), updated.enabled

    def _serve_safe_public_status(self) -> None:
        ready = _data_dir_ready(self.data_dir)
        payload = _safe_operational_status_page(
            ready=ready,
            spotify_state=self._spotify_state(),
            status=self.operational_status,
            build_revision=self.build_revision,
            inspection_hold=self.inspection_hold,
            scheduler_interval=self._scheduler_interval_setting(),
        )
        self._reply(
            HTTPStatus.OK if ready else HTTPStatus.SERVICE_UNAVAILABLE,
            payload,
        )

    def _serve_sources(self, query: str = "") -> None:
        security = self._require_admin()
        if security is None:
            return
        service = self.managed_admin_service
        synchronization = self.configuration_synchronization
        try:
            if len(query) > 256:
                raise ValueError
            params = urllib.parse.parse_qs(
                query, keep_blank_values=True, max_num_fields=2, errors="strict"
            )
            if set(params) - {"notice", "retired_page"} or any(
                len(values) != 1 for values in params.values()
            ):
                raise ValueError
            page_text = params.get("retired_page", ["1"])[0]
            if re.fullmatch(r"[1-9][0-9]{0,3}", page_text) is None:
                raise ValueError
            retired_page = int(page_text)
        except ValueError:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid source page selection")
            return
        try:
            if service is None:
                # With no OAuth, read the state but never finalize provisioning,
                # activate a migration or call Spotify.
                store = open_managed_state_store_readonly(self.data_dir)
                if synchronization is None:
                    state = store.load_readonly()
                else:
                    with synchronization.hold():
                        state = store.load_readonly()
                catalog = store.catalog
                snapshot = ManagedAdminSnapshot(
                    managed=state.playlists,
                    available_templates=(),
                    custom_templates=state.templates,
                )
            elif synchronization is None:
                snapshot = service.snapshot(readonly=self.inspection_hold)
                state = (
                    service.store.load_readonly() if self.inspection_hold else service.store.load()
                )
                catalog = service.catalog
            else:
                with synchronization.hold():
                    snapshot = service.snapshot(readonly=self.inspection_hold)
                    state = (
                        service.store.load_readonly()
                        if self.inspection_hold
                        else service.store.load()
                    )
                catalog = service.catalog
            effective_sources(catalog, state)
            selected_store = service.store if service is not None else store
            retired_ids = (
                parse_v11_operational(
                    selected_store._expected_bytes
                ).owner_inventory.retired_source_ids
                if isinstance(selected_store, ForwardOnlyManagedStateStore)
                else ()
            )
        except ManagedStateError, OSError, ValueError:
            self._reply(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                tr("Managed playlist state could not be loaded safely").encode("utf-8"),
                content_type="text/plain; charset=utf-8",
            )
            return
        if retired_page > max(1, (len(retired_ids) + 24) // 25):
            self._source_error(HTTPStatus.BAD_REQUEST, "Retired source page is unavailable")
            return
        status = self.operational_status
        last_cycle = None if status is None else status.snapshot().last_cycle
        notice_key = params.get("notice", [""])[0]
        self._reply(
            HTTPStatus.OK,
            render_sources_page(
                snapshot=snapshot,
                state=state,
                catalog=catalog,
                last_cycle=last_cycle,
                lan_mode=self._is_lan_admin_mode(),
                csrf_token=security.issue_csrf_token(),
                provider_available=service is not None,
                owner_catalog_editable=(
                    isinstance(service.store, ForwardOnlyManagedStateStore)
                    if service is not None
                    else False
                ),
                inspection_hold=self.inspection_hold,
                retired_source_ids=retired_ids,
                retired_page=retired_page,
                notice={
                    "retired-cleanup": "Retired source journals were cleaned locally. "
                    "The source ID remains permanently reserved.",
                    "source-added": "Custom source added successfully.",
                    "source-updated": "Custom source updated successfully.",
                    "source-enabled": "Custom source enabled successfully.",
                    "source-disabled": "Custom source disabled successfully.",
                    "source-deleted": "Custom source deleted successfully.",
                }.get(notice_key),
            ),
        )

    def _serve_diagnostics(self, query: str) -> None:
        if self._require_admin() is None:
            return
        store = self.diagnostic_store
        if store is None:
            self._diagnostic_history_unavailable()
            return
        notices = {
            "notice=cleared": "Diagnostic history cleared.",
            "notice=clear-failed": "Diagnostic history could not be cleared.",
            "notice=cleared-no-audit": (
                "History cleared, but the audit event could not be recorded."
            ),
        }
        notice = notices.get(query)
        try:
            filters, events, _ = self._diagnostic_events("" if notice is not None else query)
        except ValueError:
            self._invalid_diagnostic_filters()
            return
        except RuntimeError:
            self._diagnostic_history_unavailable()
            return
        page = render_diagnostics_page(
            events=events,
            filters=filters,
            display_timezone=self.diagnostic_timezone,
            timezone_label=self.diagnostic_timezone_label,
            spotify_metrics=self._spotify_metrics(),
            inspection_hold=self.inspection_hold,
            retention_days=store.retention_days,
            max_events=store.max_events,
            notice=notice,
            scheduler_interval=self._scheduler_interval_setting(),
        )
        # Only the successful diagnostics document needs script and fetch permissions.
        previous_policy = self._content_security_policy
        self._content_security_policy = previous_policy + "; script-src 'self'; connect-src 'self'"
        try:
            self._reply(HTTPStatus.OK, page)
        finally:
            self._content_security_policy = previous_policy

    def _serve_clear_diagnostics(self, query: str, fragment: str) -> None:
        security = self._require_admin()
        if security is None:
            return
        if query or fragment:
            self._invalid_diagnostic_filters()
            return
        if self.inspection_hold:
            self._inspection_locked()
            return
        if self.diagnostic_store is None:
            self._diagnostic_history_unavailable()
            return
        self._reply(
            HTTPStatus.OK,
            render_clear_diagnostics_page(csrf_token=security.issue_diagnostic_clear_token()),
        )

    def _handle_clear_diagnostics(self) -> None:
        security = self._require_admin()
        if security is None:
            return
        store = self.diagnostic_store
        if store is None:
            self._diagnostic_history_unavailable()
            return
        try:
            if self.path != "/admin/diagnostics/clear":
                raise ValueError
            form = self._read_form()
            if set(form) != {"csrf_token", "confirm"} or form["confirm"] != ["clear"]:
                raise ValueError
            token = single_form_value(form, "csrf_token")
        except ValueError:
            self._source_error(HTTPStatus.BAD_REQUEST, "Invalid diagnostic history confirmation")
            return
        if not token.isascii() or not security.consume_diagnostic_clear_token(token):
            self._source_error(HTTPStatus.FORBIDDEN, "Administration form validation failed")
            return
        try:
            removed = store.clear_history()
        except PersistenceError:
            notice = "clear-failed"
        else:
            emitted = self._admin_diagnostics().emit(
                occurred_at=datetime.now(UTC),
                severity=DiagnosticSeverity.INFO,
                component="admin",
                event_name="diagnostic_history_cleared",
                details={"outcome": "applied", "removed_count": removed},
            )
            notice = "cleared" if emitted else "cleared-no-audit"
        self._reply(
            HTTPStatus.SEE_OTHER,
            b"",
            extra_headers={"Location": f"/admin/diagnostics?notice={notice}"},
        )

    def _serve_diagnostics_live(self, query: str) -> None:
        security = self._require_admin_transport()
        if security is None:
            return
        manager = admin_session_manager_for(security)
        if (
            not security.login_available
            or manager.resolve_session(self.headers.get("Cookie"), touch=False) is None
        ):
            self._reply(
                HTTPStatus.UNAUTHORIZED,
                tr("Administration authentication required").encode(),
                content_type="text/plain; charset=utf-8",
            )
            return
        # A poll neither touches session activity nor issues a CSRF token.
        try:
            _, events, _ = self._diagnostic_events(query)
        except ValueError:
            self._invalid_diagnostic_filters()
            return
        except RuntimeError:
            self._diagnostic_history_unavailable()
            return
        self._reply(
            HTTPStatus.OK,
            render_diagnostics_fragment(
                events=events,
                display_timezone=self.diagnostic_timezone,
                inspection_hold=self.inspection_hold,
            ),
        )

    def _serve_diagnostics_export(self, query: str) -> None:
        if self._require_admin() is None:
            return
        store = self.diagnostic_store
        if store is None:
            self._diagnostic_history_unavailable()
            return
        generated_at = datetime.now(UTC)
        try:
            filters, events, result_truncated = self._diagnostic_export_events(
                query,
                observed_at=generated_at,
            )
            retention_status = store.retention_status()
        except ValueError:
            self._invalid_diagnostic_filters()
            return
        except RuntimeError, PersistenceError:
            self._diagnostic_history_unavailable()
            return

        status = self.operational_status
        snapshot = None if status is None else status.snapshot()
        last_cycle = None if snapshot is None else snapshot.last_cycle
        payload = build_diagnostic_bundle(
            events=events,
            generated_at=generated_at,
            last_cycle=last_cycle,
            retention_days=store.retention_days,
            max_events=store.max_events,
            build_revision=self.build_revision,
            filters=filters,
            result_truncated=result_truncated,
            spotify_metrics=self._spotify_metrics(),
            retention_status=retention_status,
            export_limit=MAX_DIAGNOSTIC_EXPORT_EVENTS,
        )
        self._reply(
            HTTPStatus.OK,
            payload,
            content_type="application/zip",
            extra_headers={
                "Content-Disposition": 'attachment; filename="news-playlist-diagnostics.zip"'
            },
        )

    def _diagnostic_events(
        self,
        query: str,
    ) -> tuple[DiagnosticFilters, tuple[DiagnosticEvent, ...], bool | None]:
        store = self.diagnostic_store
        if store is None:
            raise RuntimeError("diagnostic store unavailable")
        filters = parse_diagnostic_filters(query)
        observed_at = datetime.now(UTC)
        since = filters.since(now=observed_at)
        try:
            events, result_truncated = store.list_events_with_truncation(
                since=since,
                severity=filters.severity,
                source_id=filters.source_id,
                playlist_id=filters.playlist_id,
                limit=filters.limit,
            )
        except PersistenceError as exc:
            raise RuntimeError("diagnostic store unavailable") from exc
        return filters, events, result_truncated

    def _diagnostic_export_events(
        self,
        query: str,
        *,
        observed_at: datetime,
    ) -> tuple[DiagnosticFilters, tuple[DiagnosticEvent, ...], bool]:
        store = self.diagnostic_store
        if store is None:
            raise RuntimeError("diagnostic store unavailable")
        filters = parse_diagnostic_filters(query)
        since = filters.since(now=observed_at)
        try:
            events, result_truncated = store.list_events_for_export_with_truncation(
                since=since,
                severity=filters.severity,
                source_id=filters.source_id,
                playlist_id=filters.playlist_id,
                limit=MAX_DIAGNOSTIC_EXPORT_EVENTS,
            )
        except PersistenceError as exc:
            raise RuntimeError("diagnostic store unavailable") from exc
        return filters, events, result_truncated

    def _spotify_metrics(self) -> SpotifyRequestMetricsSnapshot | None:
        metrics = self.spotify_request_metrics
        return None if metrics is None else metrics.last_24_hours()

    def _invalid_diagnostic_filters(self) -> None:
        self._reply(
            HTTPStatus.BAD_REQUEST,
            tr("Invalid diagnostics filters").encode("utf-8"),
            content_type="text/plain; charset=utf-8",
        )

    def _diagnostic_history_unavailable(self) -> None:
        self._reply(
            HTTPStatus.SERVICE_UNAVAILABLE,
            tr("Diagnostic history is unavailable").encode("utf-8"),
            content_type="text/plain; charset=utf-8",
        )


def serve(
    *,
    host: str = DEFAULT_HEALTH_HOST,
    port: int = DEFAULT_HEALTH_PORT,
    data_dir: Path = DEFAULT_DATA_DIR,
    stop_event: threading.Event | None = None,
    environ: Mapping[str, str] | None = None,
    interval: timedelta | None = None,
) -> int:
    """Run the production engine using the diagnostics-aware HTTP handler."""
    handler = DiagnosticOperationalHealthHandler
    previous_timezone = handler.diagnostic_timezone
    previous_timezone_label = handler.diagnostic_timezone_label
    previous_build_revision = handler.build_revision
    display_timezone, timezone_label = _diagnostic_display_timezone(environ)
    handler.diagnostic_timezone = display_timezone
    handler.diagnostic_timezone_label = timezone_label
    handler.build_revision = resolve_build_revision(environ)
    try:
        return engine_runtime.serve(
            host=host,
            port=port,
            data_dir=data_dir,
            stop_event=stop_event,
            environ=environ,
            interval=interval,
            handler_type=handler,
        )
    finally:
        handler.diagnostic_timezone = previous_timezone
        handler.diagnostic_timezone_label = previous_timezone_label
        handler.build_revision = previous_build_revision


def _diagnostic_display_timezone(
    environ: Mapping[str, str] | None,
) -> tuple[tzinfo, str]:
    env = os.environ if environ is None else environ
    timezone_name = env.get("TZ", "").strip()
    if not timezone_name:
        return UTC, "UTC"
    try:
        return ZoneInfo(timezone_name), timezone_name
    except ZoneInfoNotFoundError, ValueError:
        return UTC, "UTC"


def _safe_operational_status_page(
    *,
    ready: bool,
    spotify_state: AuthorizationState | None,
    status: OperationalStatus | None,
    build_revision: str = "dev",
    inspection_hold: bool = False,
    scheduler_interval: SchedulerIntervalSetting | None = None,
) -> bytes:
    snapshot = (
        OperationalStatus(configured=False).snapshot() if status is None else status.snapshot()
    )
    runtime_label = tr("Ready") if ready else tr("Degraded")
    storage_label = tr("Writable") if ready else tr("Unavailable")
    engine_label = tr("Not configured")
    engine_tone: BadgeTone = "muted"
    if snapshot.configured:
        engine_label = tr("Cycle running") if snapshot.running else tr("Scheduled")
        engine_tone = "accent" if snapshot.running else "success"
    if inspection_hold:
        engine_label = tr("INSPECTION HOLD - Spotify writes suspended")
        engine_tone = "warning"

    cycle = snapshot.last_cycle
    cycle_result = (
        tr("Not run yet") if cycle is None else (tr("Success") if cycle.ok else tr("Failed"))
    )
    cycle_tone: BadgeTone = "muted" if cycle is None else ("success" if cycle.ok else "danger")
    cycle_started = "—" if cycle is None else _format_time(cycle.started_at)
    cycle_finished = "—" if cycle is None else _format_time(cycle.finished_at)
    next_run = "—" if snapshot.next_run_at is None else _format_time(snapshot.next_run_at)
    cadence = (
        ""
        if scheduler_interval is None
        else f'<p class="card-meta">{scheduler_interval_summary(scheduler_interval)}</p>'
    )
    source_rows = _safe_source_rows(cycle)
    playlist_rows = _safe_playlist_rows(cycle)
    spotify_label = tr(authorization_state_label(spotify_state))
    spotify_tone: BadgeTone = (
        "success" if spotify_state is AuthorizationState.CONNECTED else "muted"
    )
    runtime_tone: BadgeTone = "success" if ready else "danger"
    overall_label = tr("Operational")
    overall_tone: BadgeTone = "success"
    if inspection_hold:
        overall_label = tr("Operator inspection - NOT production ready")
        overall_tone = "warning"
    elif not ready:
        overall_label = tr("Runtime degraded")
        overall_tone = "danger"
    elif cycle is not None and not cycle.ok:
        overall_label = tr("Cycle needs attention")
        overall_tone = "warning"
    elif snapshot.running:
        overall_label = tr("Cycle running")
        overall_tone = "accent"

    hold_copy = tr(
        "the scheduler and all administration writes are suspended. "
        "The healthcheck only certifies HTTP/storage availability. "
        "A separate exact-state CLI release and normal restart are required."
    )
    inspection_banner = (
        '<p class="hero-copy" role="alert">'
        f"<strong>{tr('Inspection hold active:')}</strong> {hold_copy}</p>"
        if inspection_hold
        else ""
    )
    hero_copy = tr(
        "A read-only view of the engine, Spotify connection, sources and published playlists. "
        "Detailed failure context stays inside authenticated administration."
    )
    prerelease = tr(
        "Pre-release: built-in playlist templates and custom sources are supported; "
        "creating arbitrary new playlist templates is not available yet."
    )
    cycle_times = tr("Started {start} · ended {end}").format(
        start=cycle_started, end=cycle_finished
    )
    publishing_note = tr("Desired, verified and write state from the latest cycle.")
    document = f"""<!doctype html>
<html lang="{current_language()}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="dark light">
  <title>News Bulletin Playlists</title>
  <style>{web_ui_styles()}</style>
</head>
<body>
  <div class="shell">
    <a class="skip-link" href="#main-content">{tr("Skip to main content")}</a>
    <header class="topbar">
      <a class="brand" href="/" aria-label="{tr("News Bulletin Playlists status")}">
        <span class="brand-mark" aria-hidden="true">NB</span>
        <span>News Bulletin Playlists</span>
      </a>
      {status_badge(overall_label, tone=overall_tone)}
    </header>
    {render_preferences("status")}

    <main id="main-content" tabindex="-1">
      <section class="hero" aria-labelledby="page-title">
        <div>
          <p class="eyebrow">{tr("Live operational status")}</p>
          <h1 id="page-title">{tr("Your news playlists, always current.")}</h1>
          <p class="hero-copy">
            {hero_copy}
          </p>
          {inspection_banner}
          <p class="hero-copy">
            {prerelease}
          </p>
        </div>
        <div class="hero-actions">
          <a class="button button-primary" href="/admin/">{tr("Administration")}</a>
          <span class="section-note">{tr("Configuration and diagnostics are protected.")}</span>
        </div>
      </section>

      <section aria-label="{tr("Runtime summary")}">
        <div class="summary-grid">
          <article class="card summary-card">
            <p class="card-label">{tr("Runtime")}</p>
            <p class="card-value">{status_badge(runtime_label, tone=runtime_tone)}</p>
            <p class="card-meta">{tr("Persistent storage")}: {html.escape(storage_label)}</p>
          </article>
          <article class="card summary-card">
            <p class="card-label">Spotify</p>
            <p class="card-value">{status_badge(spotify_label, tone=spotify_tone)}</p>
            <p class="card-meta">{tr("Authorization state")}</p>
          </article>
          <article class="card summary-card">
            <p class="card-label">{tr("Engine")}</p>
            <p class="card-value">{status_badge(engine_label, tone=engine_tone)}</p>
            <p class="card-meta">{tr("Next run")}: {next_run}</p>
            {cadence}
          </article>
          <article class="card summary-card">
            <p class="card-label">{tr("Last cycle")}</p>
            <p class="card-value">{status_badge(cycle_result, tone=cycle_tone)}</p>
            <p class="card-meta">{cycle_times}</p>
          </article>
        </div>
      </section>

      <section class="section" aria-labelledby="sources-heading">
        <div class="section-head">
          <div>
            <p class="eyebrow">{tr("Collection")}</p>
            <h2 id="sources-heading">{tr("Sources")}</h2>
          </div>
          <p class="section-note">{tr("Public-safe source health and catalogue freshness.")}</p>
        </div>
        <div class="card table-card">
          <p class="table-scroll-hint" id="sources-scroll-hint">
            {tr("Scroll horizontally if needed to see all columns.")}
          </p>
          <div class="table-scroll public-table-scroll" role="region" tabindex="0"
               aria-labelledby="sources-heading" aria-describedby="sources-scroll-hint">
            <table aria-labelledby="sources-heading">
              <thead>
                <tr>
                  <th scope="col">{tr("Source")}</th>
                  <th scope="col">{tr("Result")}</th>
                  <th scope="col">{tr("Detector success")}</th>
                  <th scope="col">{tr("Catalogue refresh")}</th>
                  <th scope="col">{tr("Spotify state")}</th>
                </tr>
              </thead>
              <tbody>{source_rows}</tbody>
            </table>
          </div>
        </div>
      </section>

      <section class="section" aria-labelledby="playlists-heading">
        <div class="section-head">
          <div>
            <p class="eyebrow">{tr("Publishing")}</p>
            <h2 id="playlists-heading">{tr("Playlists")}</h2>
          </div>
          <p class="section-note">{publishing_note}</p>
        </div>
        <div class="card table-card">
          <p class="table-scroll-hint" id="playlists-scroll-hint">
            {tr("Scroll horizontally if needed to see all columns.")}
          </p>
          <div class="table-scroll public-table-scroll" role="region" tabindex="0"
               aria-labelledby="playlists-heading" aria-describedby="playlists-scroll-hint">
            <table aria-labelledby="playlists-heading">
              <thead>
                <tr>
                  <th scope="col">{tr("Playlist")}</th>
                  <th scope="col">{tr("Result")}</th>
                  <th scope="col">{tr("Last success")}</th>
                  <th scope="col">{tr("Items")}</th>
                  <th scope="col">{tr("Write")}</th>
                </tr>
              </thead>
              <tbody>{playlist_rows}</tbody>
            </table>
          </div>
        </div>
      </section>
    </main>

    <footer class="footer">
      <p>{tr("Read-only status · sensitive diagnostics are not exposed here.")}</p>
      <p>Copyright (c) 2026 Roberto Ribes</p>
      <p>{tr("Version")} <code>{html.escape(__version__)}</code> · {tr("Build")}
        <code>{html.escape(build_revision)}</code></p>
    </footer>
  </div>
</body>
</html>
"""
    return document.encode("utf-8")


def _safe_source_rows(cycle: EngineCycleResult | None) -> str:
    if cycle is None or not cycle.sources:
        return f'<tr><td colspan="5">{tr("No source cycle data yet.")}</td></tr>'
    rows = []
    for source in cycle.sources:
        result = (
            status_badge(tr("Success"), tone="success")
            if source.ok
            else status_badge(tr("Failed — see admin diagnostics"), tone="danger")
        )
        counts = tr("{count} cached / {requests} API requests").format(
            count=source.episode_count, requests=source.api_request_count
        )
        rows.append(
            "<tr>"
            f"<td><code>{html.escape(str(source.source_id))}</code></td>"
            f"<td>{result}</td>"
            f"<td>{_format_optional_time(source.last_detector_success_at)}</td>"
            f"<td>{_format_optional_time(source.last_catalogue_refresh_at)}</td>"
            f"<td>{html.escape(counts)}</td>"
            "</tr>"
        )
    return "".join(rows)


def _safe_playlist_rows(cycle: EngineCycleResult | None) -> str:
    if cycle is None or not cycle.playlists:
        return f'<tr><td colspan="5">{tr("No playlist cycle data yet.")}</td></tr>'
    rows = []
    for playlist in cycle.playlists:
        write_tone: BadgeTone
        if playlist.partial_added_count:
            result = status_badge(tr("Degraded — additions only"), tone="warning")
            items = tr("partial / unverified")
            write = tr("added {count} (no removals)").format(count=playlist.partial_added_count)
            write_tone = "warning"
        elif playlist.blocked_source_ids:
            blocked = ", ".join(str(source_id) for source_id in playlist.blocked_source_ids)
            result = status_badge(
                tr("Preserved — blocked by {sources}").format(sources=blocked), tone="warning"
            )
            items = tr("not evaluated / unverified")
            write = tr("preserved")
            write_tone = "warning"
        else:
            result = (
                status_badge(tr("Success"), tone="success")
                if playlist.ok
                else status_badge(tr("Failed — see admin diagnostics"), tone="danger")
            )
            applied = (
                tr("unverified") if playlist.applied_count is None else str(playlist.applied_count)
            )
            items = tr("{desired} desired / {applied} verified").format(
                desired=playlist.desired_count, applied=applied
            )
            write = (
                "—"
                if playlist.wrote is None
                else (tr("updated") if playlist.wrote else tr("unchanged"))
            )
            write_tone = "accent" if playlist.wrote else "muted"
        overflow_note = ""
        if playlist.overflow is not None:
            overflow_note = (
                "<p>"
                + status_badge(playlist_overflow_warning(playlist.overflow), tone="warning")
                + "</p>"
            )
        if playlist.overflow_status_unavailable:
            overflow_note += (
                "<p>"
                + status_badge(tr("Playlist overflow status unavailable"), tone="warning")
                + "</p>"
            )
        rows.append(
            "<tr>"
            f"<td><code>{html.escape(str(playlist.playlist_id))}</code></td>"
            f"<td>{result}{overflow_note}</td>"
            f"<td>{_format_optional_time(playlist.last_success_at)}</td>"
            f"<td>{html.escape(items)}</td>"
            f"<td>{status_badge(write, tone=write_tone)}</td>"
            "</tr>"
        )
    return "".join(rows)


def _format_optional_time(value: datetime | None) -> str:
    return "—" if value is None else _format_time(value)


def _format_time(value: datetime) -> str:
    timestamp = value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    return html.escape(timestamp)
