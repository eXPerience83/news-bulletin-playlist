"""Escaped HTML adapters for portable playlist preview and exact-second draft editing."""

from __future__ import annotations

import hashlib
import html
import json

from news_bulletin_playlist.admin_web import render_admin_shell
from news_bulletin_playlist.custom_playlist_templates import LocalPlaylistTemplate
from news_bulletin_playlist.playlist_import import (
    LinkedPlaylistImportPlan,
    LinkedPlaylistImportResult,
    PlaylistImportPreview,
    PlaylistImportResult,
)
from news_bulletin_playlist.portable_playlist_metadata import exception_payload
from news_bulletin_playlist.portable_playlists import canonical_json
from news_bulletin_playlist.source_import_web import render_source_import_rows
from news_bulletin_playlist.web_locale import current_language, tr


def upload_page(csrf: str, *, inspection_hold: bool = False) -> bytes:
    language = ' lang="es"' if current_language() == "es" else ""
    hold_note = tr(
        "Startup inspection hold is active. Playlist imports and Spotify writes are locked."
    )
    notice = (
        f'<div class="notice" role="status"{language}>{html.escape(hold_note)}</div>'
        if inspection_hold
        else ""
    )
    upload_note = tr(
        "Includes playback order and supports both linked and standalone drafts. "
        "Maximum 2 MiB; preview is read-only."
    )
    legacy_note = tr(
        "ZIP v1/v2 exports require the previous compatible release for offline conversion. "
        "Source JSON v1 and complete configuration ZIP are separate formats."
    )
    preview_label = html.escape(tr("Preview ZIP v3"))
    disabled = " disabled" if inspection_hold else ""
    return render_admin_shell(
        title="Import playlist ZIP",
        active_tab="playlists",
        intro="Local draft import; no Spotify calls. Publishing later is a separate opt-in.",
        body_html=notice
        + f'''<h2{language}>{tr("Import complete playlist ZIP v3")}</h2>
<p{language}>{html.escape(upload_note)}</p>
<form method="post" action="/admin/playlists/import/v3/preview" enctype="multipart/form-data">
<input type="hidden" name="csrf_token" value="{html.escape(csrf, quote=True)}">
<label{language}>{tr("ZIP v3 package")}
<input type="file" name="document" accept=".zip,application/zip" required{disabled}>
</label>
<button class="button button-primary" type="submit"{disabled}{language}>
{preview_label}</button></form>
<p{language}>{html.escape(legacy_note)}</p>''',
    )


def preview_page(preview: PlaylistImportPreview, preview_id: str, csrf: str) -> bytes:
    language = ' lang="es"' if current_language() == "es" else ""
    esc = html.escape
    p = preview.bundle.playlist
    details = esc(canonical_json(p).decode("utf-8"))
    ack = ""
    schema = 11
    action_url = "/admin/playlists/import/v3/apply"
    if preview.status == "create" and preview.sources.schema_version < schema:
        schema_note = tr(
            "This import explicitly adopts managed-state v{schema} (including v9 UUID "
            "identities). Older images, including v9, cannot read v{schema}. Rollback may "
            "require restoring a compatible complete backup. A portable ZIP is not a production "
            "backup."
        ).format(schema=schema)
        ack_label = tr("I accept the v{schema} compatibility and backup requirement.").format(
            schema=schema
        )
        ack = f"""<p class="notice"{language}>{esc(schema_note)}</p>
<label{language}><input type="checkbox" name="ack_schema" value="1" required>
{esc(ack_label)}</label>"""
    confirm = (
        ""
        if preview.blocked
        else ack
        + f"""<label{language}><input type="checkbox" name="confirm" value="1" required>
{tr("Confirm import as a local draft only")}</label>
<button class="button button-primary"
name="action"
value="apply" type="submit"{language}>{tr("Apply import")}</button>"""
    )
    fields = (
        f'<input type="hidden" name="csrf_token" value="{esc(csrf, quote=True)}">'
        f'<input type="hidden" name="preview_id" value="{esc(preview_id, quote=True)}">'
    )
    preview_note = tr(
        "JPEG verified byte for byte; a durable content-addressed copy will be prepared before "
        "the state commit. Imported drafts retain exact seconds, exceptions and provenance. "
        "Publishing later requires explicit confirmation to create a NEW Spotify playlist. The "
        "original Spotify destination is never restored automatically."
    )
    decision_note = tr(
        "Source decisions below show the effective local configuration when Keep local is "
        "selected. UUID comparison is calculated using those local IDs and configurations."
    )
    reason = tr(preview.reason)
    reason_language = language if reason != preview.reason else ""
    body = f"""<h2>{esc(p["display_name"])}</h2><p>UUID: <code>{esc(p["portable_id"])}</code></p>
<p><span{language}>{tr("Result")}:</span> {esc(preview.status)}.
<span{reason_language}>{esc(reason)}</span></p>
<p{language}>{esc(preview_note)}</p>
<details>
<summary{language}>
{tr("Complete imported playlist configuration and attribution")}</summary>
<pre>{details}</pre></details>
<p{language}>{esc(decision_note)}</p>
<form method="post" action="{action_url}">{fields}
<div class="table-wrap">
<table><thead><tr><th scope="col"{language}>{tr("Imported source")}</th>
<th scope="col"{language}>{tr("Show")}</th>
<th scope="col"{language}>{tr("Comparison")}</th>
<th scope="col"{language}>{tr("Local ID")}</th></tr></thead>
<tbody>{render_source_import_rows(preview.sources)}</tbody></table></div>{confirm}</form>
<form method="post" action="{action_url}">{fields}
<button class="button" name="action" value="cancel" type="submit"{language}>
{tr("Cancel import")}</button></form>"""
    return render_admin_shell(
        title="Review playlist import",
        active_tab="playlists",
        intro="Preview is read-only. Existing configuration is never overwritten.",
        body_html=body,
    )


def result_page(result: PlaylistImportResult | None) -> bytes:
    language = ' lang="es"' if current_language() == "es" else ""
    esc = html.escape
    if result is None:
        body = (
            f"<h2{language}>{tr('Import cancelled')}</h2>"
            f"<p{language}>{tr('No configuration was installed.')}</p>"
        )
    else:
        message = (
            tr("Created local draft {id} and {count} sources.").format(
                id=result.local_id, count=result.created_sources
            )
            if result.created_draft
            else tr("Reused {id}. No configuration or artwork was written.").format(
                id=result.local_id
            )
        )
        warning_note = tr(
            "Save reported a durability error; readback confirms the complete state is "
            "present. No retry was attempted. Check storage health."
        )
        warning = f'<p class="notice"{language}>{esc(warning_note)}</p>' if result.recovered else ""
        edit_label = tr("Edit local draft")
        body = (
            f"<h2{language}>{tr('Playlist import complete')}</h2>"
            f"<p{language}>{esc(message)}</p>{warning}"
            '<p><a class="button" href="/admin/playlists/imported/edit?id='
            f'{esc(result.local_id, quote=True)}"{language}>{edit_label}</a></p>'
        )
    back = f'<p><a href="/admin/"{language}>{tr("Back to playlists")}</a></p>'
    return render_admin_shell(
        title="Playlist import result",
        active_tab="playlists",
        intro="Local drafts only; Spotify is unchanged until explicitly published.",
        body_html=body + back,
    )


def imported_draft_editor(draft: LocalPlaylistTemplate, csrf: str) -> str:
    language = ' lang="es"' if current_language() == "es" else ""
    esc = html.escape
    fields = "".join(
        f'<input type="hidden" name="{name}" value="{esc(value, quote=True)}">'
        for name, value in {
            "csrf_token": csrf,
            "template_id": str(draft.id),
            "fingerprint": hashlib.sha256(repr(draft).encode()).hexdigest(),
        }.items()
    )
    exceptions = json.dumps(
        [exception_payload(e) for e in draft.duration_exceptions], ensure_ascii=False, indent=2
    )
    editor_note = tr(
        "Exact seconds and exception selectors are preserved. Removing a referenced source "
        "requires explicitly editing its exceptions. Use the existing cover upload to replace "
        "artwork. Imported origin observations and attribution remain recorded below."
    )
    return f'''<form method="post" action="/admin/playlists/imported/update">{fields}
<label><span{language}>{tr("Name")}</span>
<textarea name="display_name" maxlength="4096" required>
{esc(draft.display_name)}</textarea></label>
<label><span{language}>{tr("Description")}</span>
<textarea
name="description"
maxlength="65536">
{esc(draft.description)}</textarea>
</label>
<label><span{language}>{tr("Ordered source IDs · one per line")}</span>
<textarea
name="source_ids"
required>{esc(chr(10).join(draft.default_source_ids))}</textarea>
</label>
<label><span{language}>{tr("Countries · comma separated")}</span>
<input
name="countries"
value="{esc(",".join(draft.countries), quote=True)}">
</label>
<label><span{language}>{tr("Languages · comma separated")}</span>
<input
name="languages"
value="{esc(",".join(draft.languages), quote=True)}">
</label>
<label><span{language}>{tr("Retention hours")}</span>
<input type="number"
name="retention_hours" min="1"
max="9223372036854775807"
value="{draft.retention_hours}"
required>
</label>
<label><span{language}>{tr("Maximum episodes")}</span>
<input type="number"
name="max_episodes" min="1"
max="9223372036854775807"
value="{draft.max_episodes}"
required>
</label>
<label><span{language}>{tr("Minimum seconds")}</span>
<input type="number"
name="min_seconds" min="0"
max="9223372036854775807"
value="{draft.min_duration_seconds}"
required>
</label>
<label><span{language}>{tr("Maximum seconds")}</span>
<input type="number"
name="max_seconds" min="1"
max="9223372036854775807"
value="{draft.max_duration_seconds}"
required>
</label>
<label><span{language}>{tr("Duration exceptions · strict JSON")}</span>
<textarea
name="exceptions">{esc(exceptions)}</textarea>
</label>
<input type="hidden" name="cover_id" value="{esc(draft.cover_id, quote=True)}">
<label{language}>
<input type="checkbox"
name="hidden"
value="1"{" checked" if draft.hidden else ""}>{tr("Hide draft")}</label>
<p{language}>{esc(editor_note)}</p>
<details>
<summary{language}>{tr("Original provenance (inert, never activation instructions)")}</summary>
<pre>{esc(draft.portable_metadata or "")}</pre></details>
<button class="button" type="submit"{language}>{tr("Save imported draft")}</button></form>'''


def preview_linked_page(plan: LinkedPlaylistImportPlan, preview_id: str, csrf: str) -> bytes:
    """Review the whole linked v3 source/template closure before local publication."""
    language = ' lang="es"' if current_language() == "es" else ""
    esc = html.escape
    playlist = plan.bundle.playlist
    version = 3
    schema = 11
    action_url = "/admin/playlists/import/v3/linked/apply"
    source_rows = "".join(
        "<tr>"
        f"<td><code>{esc(str(getattr(row.incoming, 'id', 'unsupported')))}</code></td>"
        f"<td><code>{esc(row.spotify_show_id)}</code></td>"
        f"<td>{esc(row.status)}</td>"
        f"<td><code>{esc(str(row.local_id or ''))}</code></td>"
        f"<td>{esc(', '.join(row.differences) or 'none')}</td>"
        "</tr>"
        for row in plan.sources.rows
    )
    controls = ""
    if not plan.blocked:
        acknowledgement = ""
        if plan.sources.schema_version < schema:
            schema_note = tr(
                "This import promotes the local managed overlay to schema v{schema}. Older "
                "images cannot read it and ZIP does not restore full production state. Confirm "
                "this forward-only compatibility change before importing."
            ).format(schema=schema)
            ack_label = tr("I accept the local schema v{schema} compatibility change.").format(
                schema=schema
            )
            acknowledgement = f"""<p class="notice"{language}>{esc(schema_note)}</p>
<label{language}><input type="checkbox" name="ack_schema" value="1" required>
{esc(ack_label)}</label>"""
        confirm_note = tr(
            "I confirm installation of these local owner sources, full template and editable "
            "draft. No Spotify destination will be created or linked."
        )
        apply_label = tr("Apply offline ZIP v{version} import").format(version=version)
        controls = (
            acknowledgement
            + f"""
<label{language}><input type="checkbox" name="confirm" value="1" required>
{esc(confirm_note)}</label>
<button class="button button-primary" name="action" value="apply" type="submit"{language}>
{esc(apply_label)}</button>"""
        )
    fields = (
        f'<input type="hidden" name="csrf_token" value="{esc(csrf, quote=True)}">'
        f'<input type="hidden" name="preview_id" value="{esc(preview_id, quote=True)}">'
    )
    template = plan.bundle.template
    assert template is not None
    attribution = plan.bundle.template_attribution
    proposed_id = esc(str(plan.owner_template.id)) if plan.owner_template else "blocked"
    draft_note = tr(
        "The current playlist settings become an editable local draft. The full separate owner "
        "template, including unassigned sources and dormant duration exceptions, will be "
        "retained. No Spotify destination ID, OAuth or episodes are imported."
    )
    source_note = tr(
        "{count} source(s) will be installed. Other identical owner sources may be reused. "
        "Differing capabilities or unowned overlaps block the whole import."
    ).format(count=plan.sources.creates)
    template_summary = tr(
        "{sources} default sources and {exceptions} complete duration exceptions."
    ).format(
        sources=len(template.default_source_ids),
        exceptions=len(template.duration_policy.exceptions),
    )
    reason = tr(plan.reason)
    reason_language = language if reason != plan.reason else ""
    body = f"""<h2>{esc(playlist["display_name"])}</h2>
<p>ZIP v{version} · UUID <code>{esc(playlist["portable_id"])}</code></p>
<p><strong{language}>{tr("Preview")}:</strong> <span{reason_language}>{esc(reason)}</span></p>
<p{language}>{esc(source_note)}</p>
<p{language}>{esc(draft_note)}</p>
<div class="table-wrap"><table>
<thead><tr><th scope="col"{language}>{tr("Incoming ID")}</th>
<th scope="col"{language}>{tr("Spotify show")}</th>
<th scope="col"{language}>{tr("Decision")}</th>
<th scope="col"{language}>{tr("Local ID")}</th>
<th scope="col"{language}>{tr("Differences")}</th></tr></thead>
<tbody>{source_rows}</tbody></table></div>
<p><span{language}>{tr("Current selected source IDs")}:</span>
<code>{esc(", ".join(map(str, plan.selected_source_ids or ())))}</code></p>
<p><span{language}>{tr("Owner template")}:</span> <code>{proposed_id}</code>.
<span{language}>{esc(template_summary)}</span></p>
<details><summary{language}>{tr("Exact incoming playlist configuration")}</summary>
<pre>{esc(canonical_json(playlist).decode("utf-8"))}</pre></details>
<details><summary{language}>
{tr("Complete owner template, including dormant selectors and DST fold")}</summary>
<pre>{esc(repr(template))}</pre></details>
<details><summary{language}>{tr("Original template artwork attribution")}</summary>
<pre>{esc(canonical_json(attribution).decode("utf-8"))}</pre></details>
<form method="post" action="{action_url}">
{fields}{controls}</form>
<form method="post" action="{action_url}">
{fields}<button class="button" name="action" value="cancel" type="submit"{language}>
{tr("Cancel import")}</button></form>"""
    return render_admin_shell(
        title=f"Review complete ZIP v{version} import",
        active_tab="playlists",
        intro="Read-only comparison; apply is a separate local-only confirmation.",
        body_html=body,
    )


def result_linked_page(result: LinkedPlaylistImportResult | None) -> bytes:
    language = ' lang="es"' if current_language() == "es" else ""
    esc = html.escape
    version = 3
    if result is None:
        heading = tr("ZIP v{version} import cancelled").format(version=version)
        body = (
            f"<h2{language}>{esc(heading)}</h2>"
            f"<p{language}>{tr('No configuration was installed.')}</p>"
        )
    else:
        heading = tr("ZIP v{version} offline import complete").format(version=version)
        warning_note = tr(
            "A durability error occurred after publication; readback confirms the complete "
            "owner inventory and current draft. No blind retry was performed. Inspect storage "
            "health."
        )
        warning = f'<p class="notice"{language}>{esc(warning_note)}</p>' if result.recovered else ""
        spotify_note = tr(
            "Spotify was not contacted, created, linked or enabled. "
            "Review the local draft before any separate activation."
        )
        owner_label = tr("Owner template")
        draft_label = tr("Current draft")
        source_count = tr("{count} new sources.").format(count=result.created_sources)
        edit_label = tr("Edit local draft")
        body = (
            f"<h2{language}>{esc(heading)}</h2>"
            f"<p{language}>{owner_label}: <code>{esc(result.owner_template_id)}</code>. "
            f"{draft_label}: <code>{esc(result.current_draft_id)}</code>. "
            f"{esc(source_count)}</p>"
            + warning
            + f"<p{language}>{esc(spotify_note)}</p>"
            + '<p><a href="/admin/playlists/imported/edit?id='
            + esc(result.current_draft_id, quote=True)
            + f'"{language}>{edit_label}</a></p>'
        )
    back = f'<p><a href="/admin/"{language}>{tr("Back to playlists")}</a></p>'
    return render_admin_shell(
        title=f"ZIP v{version} import result",
        active_tab="playlists",
        intro="Owner configuration was imported offline; Spotify is unchanged.",
        body_html=body + back,
    )
