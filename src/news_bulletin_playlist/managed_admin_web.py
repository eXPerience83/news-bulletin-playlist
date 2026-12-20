"""Managed-playlist admin rendering and form validation helpers."""

from __future__ import annotations

import hashlib
import html
import re
import urllib.parse
from collections.abc import Mapping

from news_bulletin_playlist.admin_web import render_admin_shell, render_lan_warning
from news_bulletin_playlist.catalog import BuiltInCatalog, PlaylistTemplate
from news_bulletin_playlist.custom_cover_assets import is_uploaded_cover_id
from news_bulletin_playlist.custom_playlist_templates import (
    CUSTOM_DEFAULT_COVER_ID,
    LocalPlaylistTemplate,
)
from news_bulletin_playlist.engine import EngineCycleResult
from news_bulletin_playlist.managed_admin import (
    MAX_PLAYLIST_DESCRIPTION_LENGTH,
    MAX_PLAYLIST_NAME_LENGTH,
    MAX_SPOTIFY_BASE_DESCRIPTION_LENGTH,
    ManagedAdminSnapshot,
)
from news_bulletin_playlist.managed_provisioning import ProvisioningIntent, ProvisioningState
from news_bulletin_playlist.managed_state import (
    PLAYLIST_ORDERING_SCHEMA_VERSION,
    ManagedPlaylist,
    ManagedSource,
    ManagedState,
    effective_sources,
    template_suspended_by_quarantine,
)
from news_bulletin_playlist.models import OrderingPolicy, PlaylistId, SourceDefinition, SourceId
from news_bulletin_playlist.owner_template_records import OwnerTemplateSet
from news_bulletin_playlist.persistence import PlaylistOverflow
from news_bulletin_playlist.playlist_examples import example_draft_id, resolve_example_sources
from news_bulletin_playlist.playlist_import_web import imported_draft_editor
from news_bulletin_playlist.portable_playlists_web import portable_controls
from news_bulletin_playlist.spotify.auth import AuthorizationState
from news_bulletin_playlist.spotify.authorization_display import authorization_state_label
from news_bulletin_playlist.web_locale import current_language, tr, tr_html
from news_bulletin_playlist.web_ui import playlist_overflow_warning, status_badge


def render_managed_admin_page(
    *,
    snapshot: ManagedAdminSnapshot,
    catalog: BuiltInCatalog,
    spotify_state: AuthorizationState | None,
    csrf_token: str,
    last_cycle: EngineCycleResult | None,
    lan_mode: bool,
    state: ManagedState,
    playlist_overflows: Mapping[tuple[PlaylistId, str], PlaylistOverflow] | None = None,
    overflow_load_failed: bool = False,
    notice: str | None = None,
    error: str | None = None,
    inspection_hold: bool = False,
    owner_catalog_editable: bool = False,
) -> bytes:
    """Render playlist policy and lifecycle controls in the shared admin shell."""

    language = ' lang="es"' if current_language() == "es" else ""
    spotify_connected = spotify_state is AuthorizationState.CONNECTED
    sources = effective_sources(catalog, state)
    spotify_label = tr(authorization_state_label(spotify_state))
    managed = (
        "".join(
            _managed_card(
                playlist,
                catalog=catalog,
                csrf_token=csrf_token,
                last_cycle=last_cycle,
                stored_overflow=(
                    None
                    if playlist_overflows is None
                    else playlist_overflows.get((playlist.id, playlist.destination.external_id))
                ),
                overflow_map_loaded=playlist_overflows is not None,
                overflow_load_failed=overflow_load_failed,
                custom_sources=state.sources,
                sources=sources,
                state=state,
                owner_catalog_editable=owner_catalog_editable,
                inspection_hold=inspection_hold,
            )
            for playlist in snapshot.managed
        )
        or f'<p class="empty"{language}>{tr("No managed playlists yet.")}</p>'
    )
    if snapshot.provisioning_intent is not None:
        pending_message = tr(
            "Resolve the pending playlist creation before activating another template."
        )
        available = f'<p class="empty"{language}>{html.escape(pending_message)}</p>'
    else:
        available = (
            "".join(
                _template_card(
                    template,
                    catalog=catalog,
                    csrf_token=csrf_token,
                    spotify_connected=spotify_connected,
                    sources=sources,
                    custom_source_ids=frozenset(source.id for source in state.sources),
                )
                for template in snapshot.available_templates
            )
            or f'<p class="empty"{language}>'
            f"{tr('No additional playlist templates are available.')}</p>"
        )
    custom_sources = frozenset(source.id for source in state.sources)
    drafts = (
        "".join(
            _custom_draft_card(
                draft,
                catalog=catalog,
                csrf_token=csrf_token,
                sources=sources,
                custom_source_ids=custom_sources,
                spotify_connected=spotify_connected,
                managed=snapshot.managed,
                provisioning_intent=snapshot.provisioning_intent,
                schema_version=state.schema_version,
                inspection_hold=inspection_hold,
            )
            for draft in snapshot.custom_templates
        )
        or f'<p class="empty"{language}>{tr("No custom playlist drafts yet.")}</p>'
    )
    examples = "".join(
        _example_card(
            example, csrf_token=csrf_token, sources=sources, drafts=snapshot.custom_templates
        )
        for example in snapshot.playlist_examples
    )
    new_draft = _custom_draft_create_form(
        catalog=catalog,
        csrf_token=csrf_token,
        sources=sources,
        custom_source_ids=custom_sources,
    )
    owner_defaults_note = tr(
        "Edit saved defaults locally. IDs, assigned source order, "
        "inactive duration exceptions and artwork references stay intact."
    )
    owner_inventory_note = tr(
        "Includes all saved owner templates, sources and template artwork, "
        "including unused records. Does not include playlists or operational history."
    )
    owned_templates = (
        f'<section class="section admin-section"><h2{language}>'
        f"{tr('Installation-owned templates')}</h2>"
        f'<p class="muted"{language}>{html.escape(owner_defaults_note)}</p>'
        f'<p><a class="button" href="/admin/playlists/owner-inventory.json"{language}>'
        f"{tr('Export owner inventory')}</a></p>"
        f'<p class="muted"{language}>{html.escape(owner_inventory_note)}</p>'
        f"<details><summary{language}>{tr('Manage saved owner templates')}</summary>"
        '<div class="admin-grid">'
        + "".join(
            _owner_template_edit_form(
                template,
                csrf_token=csrf_token,
                can_delete=(
                    not state.quarantined_templates
                    and all(playlist.template_id != template.id for playlist in snapshot.managed)
                    and (
                        snapshot.provisioning_intent is None
                        or snapshot.provisioning_intent.template_id != template.id
                    )
                ),
            )
            for template in catalog.playlists
        )
        + "</div></details></section>"
        if owner_catalog_editable
        else ""
    )
    spotify_action = tr("Reconnect Spotify") if spotify_connected else tr("Connect Spotify")
    authorization_note = tr("Spotify authorization: {state}").format(state=spotify_label)
    active_note = tr(
        "Each playlist keeps its own source selection and duration range. A source "
        "shared by several playlists is still fetched only once per engine cycle."
    )
    draft_note = tr(
        "Save and edit your own playlist templates here. Draft changes stay under "
        "/data and do not call Spotify. Publishing a draft will be a separate action."
    )
    examples_note = tr(
        "Choose an example to create a local draft only. Sources must first be imported "
        "separately from their JSON presets. No Spotify destination is created."
    )
    examples_summary = tr("Browse optional examples ({count})").format(
        count=len(snapshot.playlist_examples)
    )
    templates_summary = tr("Browse available templates ({count})").format(
        count=len(snapshot.available_templates)
    )
    configuration_note = tr(
        "Configuration ZIP includes all owner templates, sources, playlists, drafts and "
        "their artwork. It excludes Spotify destination links and operational history."
    )
    collection_note = tr(
        "The collection contains managed playlists and drafts, not a complete installation "
        "backup. Unreferenced owner templates and sources are not included."
    )
    hold_heading = tr("Startup inspection hold: Spotify writes are suspended")
    hold_message = tr(
        "The original playlists and source policies can be inspected here. "
        "The scheduler is not running, Admin write forms and OAuth callback are blocked, "
        "and healthz only reports service health, not production readiness. "
        "Release requires an exact v11 SHA-256 confirmation using the CLI "
        "and a normal process restart. No Spotify write was authorized by migration."
    )
    quarantine_heading = tr("Custom playlist drafts require repair")
    quarantine_message = tr(
        "One or more saved local drafts are invalid. Their original data is "
        "preserved; affected playlist destinations are suspended without "
        "modifying Spotify. Other validated playlists remain available. "
        "Back up /data/managed-state-v11.json and its associated data before "
        "repairing this state."
    )
    actions = f"""
<form method="post" action="/admin/spotify/connect">
  {_hidden_input("csrf_token", csrf_token)}
  <button class="button" type="submit"{language}>{html.escape(spotify_action)}</button>
</form>
"""
    body = "".join(
        (
            render_lan_warning() if lan_mode else "",
            _message("notice", notice),
            _message("error", error),
            (
                f'<section class="warning" role="alert"{language}>'
                f"<h2>{html.escape(hold_heading)}</h2>"
                f"<p>{html.escape(hold_message)}</p></section>"
                if inspection_hold
                else ""
            ),
            (
                '<section class="warning" role="alert">'
                f"<h2{language}>{html.escape(quarantine_heading)}</h2>"
                f"<p{language}>{html.escape(quarantine_message)}</p>"
                + _quarantine_repair_controls(
                    state=state,
                    catalog=catalog,
                    csrf_token=csrf_token,
                    provisioning_intent=snapshot.provisioning_intent,
                )
                + "</section>"
                if state.quarantined_templates
                else ""
            ),
            _provisioning_recovery(snapshot.provisioning_intent, csrf_token=csrf_token),
            f"""
<section class="section admin-section" aria-labelledby="active-playlists-heading">
  <div class="section-head">
    <div>
      <p class="eyebrow"{language}>{tr("Published")}</p>
      <h2 id="active-playlists-heading"{language}>{tr("Active playlists")}</h2>
    </div>
    <p class="section-note"{language}>{html.escape(authorization_note)}</p>
  </div>
  <p class="muted"{language}>{html.escape(active_note)}</p>
  <div class="admin-grid">{managed}</div>
</section>
<section class="section admin-section" aria-labelledby="custom-playlists-heading">
  <div class="section-head">
    <div>
      <p class="eyebrow"{language}>{tr("Local drafts")}</p>
      <h2 id="custom-playlists-heading"{language}>{tr("My playlists")}</h2>
    </div>
  </div>
  <p class="muted"{language}>{html.escape(draft_note)}</p>
  <p><a class="button" href="/admin/playlists/import"{language}>{tr("Import playlist ZIP")}</a></p>
  <details>
    <summary{language}>{tr("Export playlists and configuration")}</summary>
    <p><a class="button" href="/admin/playlists/export-all.zip"{language}>
         {tr("Export all ZIP v3")}</a>
       <a class="button" href="/admin/playlists/export-configuration.zip"{language}>
         {tr("Export configuration")}</a></p>
    <p class="muted"{language}>{html.escape(configuration_note)}</p>
    <p class="muted"{language}>{html.escape(collection_note)}</p>
  </details>
  {new_draft}
  <div class="admin-grid">{drafts}</div>
</section>
<section class="section admin-section" aria-labelledby="playlist-examples-heading">
  <div class="section-head"><div>
    <p class="eyebrow"{language}>{tr("Not installed")}</p>
    <h2 id="playlist-examples-heading"{language}>{tr("Playlist examples")}</h2>
  </div></div>
  <p class="muted"{language}>{html.escape(examples_note)}</p>
  <details>
    <summary{language}>{html.escape(examples_summary)}</summary>
    <div class="admin-grid">{examples}</div>
  </details>
</section>
<section class="section admin-section" aria-labelledby="available-playlists-heading">
  <div class="section-head">
    <div>
      <p class="eyebrow"{language}>{tr("Templates")}</p>
      <h2 id="available-playlists-heading"{language}>{tr("Available playlists")}</h2>
    </div>
  </div>
  <p class="muted"{language}>
    {tr("Review saved defaults before creating a Spotify playlist.")}</p>
  <details>
    <summary{language}>{html.escape(templates_summary)}</summary>
    <div class="admin-grid">{available}</div>
  </details>
</section>
{owned_templates}
""",
        )
    )
    if inspection_hold:
        body = _disable_inspection_forms(body)
        actions = _disable_inspection_forms(actions)
    return render_admin_shell(
        title="Playlists",
        active_tab="playlists",
        intro=(
            "Manage which playlists are published, which sources feed each one and the current "
            "duration policy."
        ),
        body_html=body,
        actions_html=actions,
    )


def _disable_inspection_forms(markup: str) -> str:
    """Disable controls in rendered POST forms, leaving read-only links available."""

    def disable_control(match: re.Match[str]) -> str:
        tag = match.group()
        attributes = re.sub(r'"[^"]*"', '""', tag)
        if 'name="csrf_token"' in tag or re.search(r"\sdisabled(?:\s|=|>)", attributes):
            return tag
        return tag[:-1] + " disabled>"

    def disable_form(match: re.Match[str]) -> str:
        return re.sub(r"<(?:input|button|select|textarea)\b[^>]*>", disable_control, match.group())

    return re.sub(r'<form method="post"[^>]*>.*?</form>', disable_form, markup, flags=re.DOTALL)


def _owner_template_edit_form(
    template: PlaylistTemplate, *, csrf_token: str, can_delete: bool
) -> str:
    """Never discard dormant exceptions by flattening historical templates."""

    def esc(value: object) -> str:
        return html.escape(str(value), quote=True)

    language = ' lang="es"' if current_language() == "es" else ""
    digest = hashlib.sha256(OwnerTemplateSet((template,)).serialize()).hexdigest()
    policy = template.duration_policy
    delete_control = (
        f"""
  <form method="post" action="/admin/playlists/templates/owner/delete">
    {_hidden_input("csrf_token", csrf_token)}
    {_hidden_input("template_id", str(template.id))}
    {_hidden_input("template_digest", digest)}
    <label{language}><input type="checkbox" name="confirm_owner_delete" value="1" required>
      {tr("Delete this unused installation-owned template")}</label>
    <button class="button button-danger" type="submit"{language}>
      {tr("Delete owner template")}</button>
  </form>
"""
        if can_delete
        else (
            f'<p class="muted"{language}>'
            f"{tr('Deletion is blocked while referenced or quarantined.')}</p>"
        )
    )
    return f"""
<details class="card playlist-card">
  <summary><span{language}>{tr("Edit owner template")}:</span>
    {html.escape(template.display_name)}</summary>
  <p class="muted">ID <code>{esc(template.id)}</code>;
     <span{language}>{tr("sources")}</span> {len(template.default_source_ids)};
     <span{language}>{tr("retained exceptions")}</span> {len(policy.exceptions)}.</p>
  <form method="post" action="/admin/playlists/templates/owner/update">
    {_hidden_input("csrf_token", csrf_token)}
    {_hidden_input("template_id", str(template.id))}
    {_hidden_input("template_digest", digest)}
    <label><span{language}>{tr("Name")}</span>
      <input name="display_name" required maxlength="4096"
             value="{esc(template.display_name)}">
    </label>
    <label><span{language}>{tr("Description")}</span>
      <textarea name="description" rows="3">{html.escape(template.description)}</textarea>
    </label>
    <label><span{language}>{tr("Retention hours")}</span>
      <input name="retention_hours" type="number" min="1"
             value="{template.retention_hours}" required>
    </label>
    <label><span{language}>{tr("Maximum episodes")}</span>
      <input name="max_episodes" type="number" min="1"
             value="{template.max_episodes}" required>
    </label>
    <label><span{language}>{tr("Minimum duration (seconds)")}</span>
      <input name="min_duration_seconds" type="number" min="0"
             value="{policy.default_min_seconds}" required>
    </label>
    <label><span{language}>{tr("Maximum duration (seconds)")}</span>
      <input name="max_duration_seconds" type="number" min="1"
             value="{policy.default_max_seconds}" required>
    </label>
    <button class="button button-primary" type="submit"{language}>
      {tr("Save owner template")}</button>
  </form>
  {delete_control}
</details>
"""


def single_form_value(
    form: Mapping[str, list[str]],
    name: str,
    *,
    required: bool = True,
) -> str:
    values = form.get(name, [])
    if not values and not required:
        return ""
    if len(values) != 1:
        raise ValueError(f"Exactly one {name} value is required")
    return values[0]


def duration_minutes_from_form(form: Mapping[str, list[str]], bound: str) -> int | None:
    name = f"{bound}_duration_minutes"
    values = form.get(name, [])
    if not values:
        return None
    raw = single_form_value(form, name)
    try:
        minutes = int(raw.strip())
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if minutes < 0:
        raise ValueError("duration minutes must be non-negative")
    return minutes


def playlist_id_from_form(form: Mapping[str, list[str]]) -> PlaylistId:
    value = single_form_value(form, "playlist_id").strip()
    if not value:
        raise ValueError("playlist_id must not be empty")
    return PlaylistId(value)


def _quarantine_repair_controls(
    *,
    state: ManagedState,
    catalog: BuiltInCatalog,
    csrf_token: str,
    provisioning_intent: ProvisioningIntent | None,
) -> str:
    """Show a deliberate local-only operation without exposing damaged raw JSON."""
    language = ' lang="es"' if current_language() == "es" else ""
    published_blocker = any(
        template_suspended_by_quarantine(catalog, state, playlist.template_id)
        for playlist in state.playlists
    )
    if published_blocker or provisioning_intent is not None:
        message = tr(
            "Repair is disabled while a published destination "
            "or pending provisioning references unresolved custom state. "
            "Preserve the backup and restore or repair the file with operator review."
        )
        return f'<p class="muted"{language}>{html.escape(message)}</p>'
    rows = []
    for index, item in enumerate(state.quarantined_templates):
        fingerprint = hashlib.sha256(item.raw_json.encode("utf-8")).hexdigest()
        if item.template_id:
            label = f"<code>{html.escape(item.template_id[:80])}</code>"
        else:
            unidentified = tr("unidentified record #{number}").format(number=index + 1)
            label = f"<code{language}>{html.escape(unidentified[:80])}</code>"
        backup_note = tr(
            "I have verified a local backup of /data/managed-state-v11.json and its associated data"
        )
        rows.append(
            '<form method="post" action="/admin/playlists/templates/quarantine/discard">'
            + _hidden_input("csrf_token", csrf_token)
            + _hidden_input("quarantine_index", str(index))
            + _hidden_input("quarantine_fingerprint", fingerprint)
            + f"<p><span{language}>{tr('Record')}:</span> {label} "
            + f"({html.escape(item.reason)})</p>"
            + f'<label{language}><input type="checkbox" name="backup_confirmed" value="1" required>'
            + f" {html.escape(backup_note)}</label>"
            + f'<button class="button button-danger" type="submit"{language}>'
            + tr("Discard this local damaged draft (does not touch Spotify)")
            + "</button>"
            + "</form>"
        )
    return "".join(rows)


def _managed_card(
    playlist: ManagedPlaylist,
    *,
    catalog: BuiltInCatalog,
    csrf_token: str,
    last_cycle: EngineCycleResult | None,
    stored_overflow: PlaylistOverflow | None = None,
    overflow_map_loaded: bool = False,
    overflow_load_failed: bool = False,
    custom_sources: tuple[ManagedSource, ...],
    sources: tuple[SourceDefinition, ...],
    state: ManagedState,
    owner_catalog_editable: bool = False,
    inspection_hold: bool = False,
) -> str:
    language = ' lang="es"' if current_language() == "es" else ""
    outcome = None
    if last_cycle is not None:
        outcome = next(
            (item for item in last_cycle.playlists if item.playlist_id == playlist.id),
            None,
        )
    if outcome is None:
        result = status_badge(tr("No cycle data"), tone="muted")
    elif outcome.ok:
        result = status_badge(tr("Success"), tone="success")
    else:
        result = status_badge(tr("Failed — see Diagnostics"), tone="danger")
    cycle_counts = ""
    if outcome is not None:
        applied = str(outcome.applied_count) if outcome.applied_count is not None else tr("unknown")
        counts = tr("Last cycle: applied {applied} · desired {desired}").format(
            applied=applied, desired=outcome.desired_count
        )
        cycle_counts = f'<p class="muted"{language}>{html.escape(counts)}</p>'
    overflow = stored_overflow
    if (
        outcome is not None
        and not overflow_map_loaded
        and outcome.overflow is not None
        and outcome.overflow.destination_id == playlist.destination.external_id
        and (overflow is None or outcome.overflow.observed_at >= overflow.observed_at)
    ):
        overflow = outcome.overflow
    overflow_note = ""
    if overflow is not None and overflow.destination_id == playlist.destination.external_id:
        badge = status_badge(playlist_overflow_warning(overflow), tone="warning")
        overflow_note = f'<p role="alert"{language}>{badge}</p>'
    if overflow_load_failed or (outcome is not None and outcome.overflow_status_unavailable):
        badge = status_badge(tr("Playlist overflow status unavailable"), tone="warning")
        overflow_note += f'<p role="alert"{language}>{badge}</p>'
    spotify_url = "https://open.spotify.com/playlist/" + urllib.parse.quote(
        playlist.destination.external_id,
        safe="",
    )
    status_label = (
        status_badge(tr("Active"), tone="success")
        if playlist.enabled
        else status_badge(tr("Paused"), tone="warning")
    )
    if template_suspended_by_quarantine(catalog, state, playlist.template_id):
        quarantine_note = tr(
            "Reconciliation and administrative changes are blocked until the saved "
            "template is repaired. The Spotify destination remains untouched."
        )
        return f"""
<article class="card playlist-card">
  <h3>{html.escape(playlist.display_name)}</h3>
  <p{language}>{status_badge(tr("Suspended — invalid template"), tone="danger")}</p>
  <p{language}>{html.escape(quarantine_note)}</p>
  {overflow_note}
  <p><a href="{html.escape(spotify_url, quote=True)}" target="_blank"
        rel="noopener noreferrer"{language}>{tr("Open unchanged Spotify playlist")}</a></p>
</article>
"""
    fields = _playlist_policy_fields(
        display_name=playlist.display_name,
        description=playlist.description,
        min_duration_seconds=playlist.min_duration_seconds,
        duration_seconds=playlist.max_duration_seconds,
        sources=sources,
        custom_source_ids=frozenset(source.id for source in custom_sources),
        selected_source_ids=set(playlist.source_ids),
        source_prefix=f"edit-{playlist.id}",
        enabled=playlist.enabled,
    )
    # A migrated v11 playlist is just as owner-managed as a newly created one.
    # Historical template prefixes are not an ownership or permission boundary.
    can_edit_cover = owner_catalog_editable or str(playlist.template_id).startswith("custom_")
    upload_form = (
        _owner_cover_upload_form(
            csrf_token=csrf_token,
            target_kind="managed",
            target_id=str(playlist.id),
            active_on_spotify=True,
        )
        if can_edit_cover and not inspection_hold
        else ""
    )
    cover_label = tr("Selected cover (local only; apply to Spotify separately)")
    cover_control = (
        f"<label{language}>{cover_label}"
        f'<select name="cover_id">{_custom_cover_options(catalog, playlist.cover_id)}</select>'
        "</label>"
        if can_edit_cover and not inspection_hold
        else _hidden_input("cover_id", playlist.cover_id)
    )
    if can_edit_cover and inspection_hold:
        locked_cover = tr(
            "Cover selection and uploads are locked during startup inspection. "
            "The existing Spotify cover is unchanged."
        )
        cover_control += f'<p class="muted"{language}>{html.escape(locked_cover)}</p>'
    policy_summary = tr("{sources} assigned sources · {hours} h retention · max {max} episodes")
    policy_summary = policy_summary.format(
        sources=len(playlist.source_ids), hours=playlist.retention_hours, max=playlist.max_episodes
    )
    order_label = tr(_ordering_label(playlist.ordering_override))
    sync_note = tr("Spotify metadata/cover sync is independent from bulletin policy changes.")
    sync_label = html.escape(tr("Apply Spotify metadata & cover"))
    return f"""
<article class="card playlist-card">
  <div class="card-head">
    {_cover_image(playlist.cover_id, playlist.display_name)}
    <div>
      <h3>{html.escape(playlist.display_name)}</h3>
      <p{language}>{status_label} {result}</p>
      <p><a href="{html.escape(spotify_url, quote=True)}" target="_blank"
            rel="noopener noreferrer"{language}>{tr("Open in Spotify")}</a></p>
      <p class="muted"{language}>{html.escape(policy_summary)}</p>
      <p class="muted"{language}>{tr("Playback order")}: {html.escape(order_label)}</p>
      {cycle_counts}
      {overflow_note}
    </div>
  </div>
  {portable_controls("managed", str(playlist.id), playlist.portable_id)}
  <details>
    <summary{language}>{tr("Edit playlist settings")}</summary>
  <form method="post" action="/admin/playlists/update">
    {_hidden_input("csrf_token", csrf_token)}
    {_hidden_input("playlist_id", str(playlist.id))}
    {cover_control}
    {fields}
    <button class="button" type="submit"{language}>{tr("Save playlist")}</button>
  </form>
  {upload_form}
  {
        _ordering_form(
            "managed",
            str(playlist.id),
            playlist.ordering_override,
            csrf_token,
            state.schema_version,
            inspection_hold,
        )
    }
  </details>
  <details>
    <summary{language}>{tr("Spotify management")}</summary>
    <p class="muted"{language}>{html.escape(sync_note)}</p>
  <form method="post" action="/admin/playlists/sync">
    {_hidden_input("csrf_token", csrf_token)}
    {_hidden_input("playlist_id", str(playlist.id))}
    <button class="button" type="submit"{language}>{sync_label}</button>
  </form>
  <form method="post" action="/admin/playlists/stop">
    {_hidden_input("csrf_token", csrf_token)}
    {_hidden_input("playlist_id", str(playlist.id))}
    <button class="button button-danger" type="submit"{language}>
      {tr("Stop managing (keep Spotify playlist)")}
    </button>
  </form>
  </details>
</article>
"""


def _template_card(
    template: PlaylistTemplate,
    *,
    catalog: BuiltInCatalog,
    csrf_token: str,
    spotify_connected: bool,
    sources: tuple[SourceDefinition, ...],
    custom_source_ids: frozenset[SourceId],
) -> str:
    language = ' lang="es"' if current_language() == "es" else ""
    disabled = "" if spotify_connected else " disabled"
    connect_hint = tr("Connect Spotify before activation.")
    hint = "" if spotify_connected else f'<p class="muted"{language}>{connect_hint}</p>'
    fields = _playlist_policy_fields(
        display_name=template.display_name,
        description=template.description,
        duration_seconds=template.duration_policy.default_max_seconds,
        min_duration_seconds=template.duration_policy.default_min_seconds,
        sources=sources,
        custom_source_ids=custom_source_ids,
        selected_source_ids=set(template.default_source_ids),
        source_prefix=f"new-{template.id}",
        enabled=None,
    )
    create_label = tr("Create Spotify playlist")
    create_note = tr("Creates a Spotify playlist and uploads the bundled cover when permitted.")
    return f"""
<article class="card playlist-card">
  <div class="card-head">
    {_cover_image(template.cover_id, template.display_name)}
    <div>
      <h3>{html.escape(template.display_name)}</h3>
      <p{language}>{status_badge(tr("Saved template"), tone="muted")}</p>
      <p class="muted"{language}>{html.escape(create_note)}</p>
    </div>
  </div>
  <form method="post" action="/admin/playlists/activate">
    {_hidden_input("csrf_token", csrf_token)}
    {_hidden_input("template_id", str(template.id))}
    {_hidden_input("cover_id", template.cover_id)}
    {fields}
    {hint}
    <button class="button" type="submit"{disabled}{language}>{create_label}</button>
  </form>
</article>
"""


def _example_card(
    example: PlaylistTemplate,
    *,
    csrf_token: str,
    sources: tuple[SourceDefinition, ...],
    drafts: tuple[LocalPlaylistTemplate, ...],
) -> str:
    language = ' lang="es"' if current_language() == "es" else ""
    download_label = html.escape(tr("Download source preset (JSON)"))
    import_label = html.escape(tr("Import sources"))
    import_note = html.escape(tr("Import required source presets first, then return here:"))
    resolved = resolve_example_sources(example, sources)
    existing = any(draft.id == example_draft_id(example) for draft in drafts)
    needs = "".join(
        "<li>"
        + html.escape(source.display_name)
        + ' — <a href="/admin/sources/preset.json?source_id='
        + urllib.parse.quote(str(source.id), safe="")
        + f'"{language}>{download_label}</a></li>'
        for source in resolved.missing
    )
    inactive = ", ".join(html.escape(source.display_name) for source in resolved.disabled)
    requirements = (
        f'<p class="muted"{language}>{import_note}</p>'
        + "<ul>"
        + needs
        + "</ul>"
        + f'<p><a href="/admin/sources/import"{language}>{import_label}</a></p>'
        if needs
        else ""
    )
    if inactive:
        inactive_note = html.escape(tr("Enable these installed sources before creating the draft:"))
        requirements += f'<p class="muted"{language}>{inactive_note} {inactive}</p>'
    ready = not resolved.missing and not resolved.disabled and not existing
    saved_note = html.escape(tr("Already saved as a local draft. Edit it under My playlists."))
    create_label = html.escape(tr("Create local draft from example"))
    disabled = "" if ready else " disabled"
    button = (
        f'<p class="muted"{language}>{saved_note}</p>'
        if existing
        else f'<button class="button" type="submit"{disabled}{language}>{create_label}</button>'
    )
    summary = tr(
        "Duration: {minimum}–{maximum} seconds; retention: {hours} hours; max episodes: {count}."
    ).format(
        minimum=example.duration_policy.default_min_seconds,
        maximum=example.duration_policy.default_max_seconds,
        hours=example.retention_hours,
        count=example.max_episodes,
    )
    return f"""
<article class="card playlist-card">
  <div class="card-head">
    {_cover_image(example.cover_id, example.display_name)}
    <div>
      <h3>{html.escape(example.display_name)}</h3>
      <p{language}>{status_badge(tr("Bundled example"), tone="muted")}</p>
    </div>
  </div>
  <p>{html.escape(example.description)}</p>
  <p class="muted"{language}>{html.escape(summary)}</p>
  {requirements}
  <form method="post" action="/admin/playlists/templates/from-example">
    {_hidden_input("csrf_token", csrf_token)}
    {_hidden_input("example_id", str(example.id))}
    {button}
  </form>
</article>
"""


def _custom_cover_options(catalog: BuiltInCatalog, selected_cover: str) -> str:
    """Keep draft and managed-custom cover choices consistent."""
    language = ' lang="es"' if current_language() == "es" else ""
    default_label = html.escape(tr("News Bulletin · Custom (default)"))
    uploaded_label = html.escape(tr("My uploaded image"))
    default_option = (
        f'<option value="{CUSTOM_DEFAULT_COVER_ID}"'
        f"{' selected' if selected_cover == CUSTOM_DEFAULT_COVER_ID else ''}{language}>"
        f"{default_label}</option>"
    )
    uploaded_option = (
        f'<option value="{html.escape(selected_cover, quote=True)}" selected{language}>'
        f"{uploaded_label}</option>"
        if is_uploaded_cover_id(selected_cover)
        else ""
    )
    return (
        uploaded_option
        + default_option
        + "".join(
            f'<option value="{html.escape(template.cover_id, quote=True)}"'
            f"{' selected' if template.cover_id == selected_cover else ''}>"
            f"{html.escape(template.display_name)}</option>"
            for template in catalog.playlists
        )
    )


def _custom_draft_fields(
    draft: LocalPlaylistTemplate | None,
    *,
    catalog: BuiltInCatalog,
    sources: tuple[SourceDefinition, ...],
    custom_source_ids: frozenset[SourceId],
    prefix: str,
) -> str:
    language = ' lang="es"' if current_language() == "es" else ""
    if draft is None:
        name, description, low, high, selected = "", "", 0, 1800, set()
    else:
        name, description = draft.display_name, draft.description
        low, high = draft.min_duration_seconds, draft.max_duration_seconds
        selected = set(draft.default_source_ids)
    policy = _playlist_policy_fields(
        display_name=name,
        description=description,
        min_duration_seconds=low,
        duration_seconds=high,
        sources=sources,
        custom_source_ids=custom_source_ids,
        selected_source_ids=selected,
        source_prefix=prefix,
        enabled=None,
    )
    selected_cover = draft.cover_id if draft is not None else CUSTOM_DEFAULT_COVER_ID
    covers = _custom_cover_options(catalog, selected_cover)
    retention = 48 if draft is None else draft.retention_hours
    maximum = 100 if draft is None else draft.max_episodes
    languages = "" if draft is None else ", ".join(str(x) for x in draft.languages)
    countries = "" if draft is None else ", ".join(str(x) for x in draft.countries)
    hidden = ""
    if draft is not None:
        checked = " checked" if draft.hidden else ""
        hide_label = tr("Hide draft from future activation choices")
        hidden = (
            f'<label{language}><input type="checkbox" name="hidden" value="1"{checked}>'
            f" {hide_label}</label>"
        )
    cover_label = tr("Cover · choose a bundled design (or upload your own after saving the draft)")
    local_note = tr("Local draft only. No Spotify destination is created, changed or removed.")
    return f"""
{policy}
<label{language}>{cover_label}
  <select name="cover_id">{covers}</select>
</label>
<div class="duration-row">
  <label{language}>{tr("Retention · hours")}
    <input type="number" name="retention_hours" min="1" max="720" required
           value="{retention}">
  </label>
  <label{language}>{tr("Maximum episodes")}
    <input type="number" name="max_episodes" min="1" max="100" required
           value="{maximum}">
  </label>
</div>
<label{language}>{tr("Languages · comma-separated tags (optional)")}
  <input type="text" name="language_tags" placeholder="es-ES, en"
         value="{html.escape(languages, quote=True)}">
</label>
<label{language}>{tr("Countries · comma-separated ISO codes (optional)")}
  <input type="text" name="country_codes" placeholder="ES, FR"
         value="{html.escape(countries, quote=True)}">
</label>
{hidden}
<p class="muted"{language}>{local_note}</p>
"""


def _custom_draft_create_form(
    *,
    catalog: BuiltInCatalog,
    csrf_token: str,
    sources: tuple[SourceDefinition, ...],
    custom_source_ids: frozenset[SourceId],
) -> str:
    language = ' lang="es"' if current_language() == "es" else ""
    fields = _custom_draft_fields(
        None,
        catalog=catalog,
        sources=sources,
        custom_source_ids=custom_source_ids,
        prefix="custom-draft-new",
    )
    return f"""
<details class="card playlist-card">
  <summary{language}>{tr("Create new playlist draft")}</summary>
  <form method="post" action="/admin/playlists/templates/create">
    {_hidden_input("csrf_token", csrf_token)}
    {fields}
    <button class="button button-primary" type="submit"{language}>{tr("Save local draft")}</button>
  </form>
</details>
"""


def _custom_draft_card(
    draft: LocalPlaylistTemplate,
    *,
    catalog: BuiltInCatalog,
    csrf_token: str,
    sources: tuple[SourceDefinition, ...],
    custom_source_ids: frozenset[SourceId],
    spotify_connected: bool,
    managed: tuple[ManagedPlaylist, ...],
    provisioning_intent: ProvisioningIntent | None,
    schema_version: int,
    inspection_hold: bool,
) -> str:
    language = ' lang="es"' if current_language() == "es" else ""
    if draft.portable_metadata is not None:
        fields = ""
    else:
        fields = _custom_draft_fields(
            draft,
            catalog=catalog,
            sources=sources,
            custom_source_ids=custom_source_ids,
            prefix=f"custom-draft-{draft.id}",
        )
    referenced = any(playlist.template_id == draft.id for playlist in managed) or (
        provisioning_intent is not None and provisioning_intent.template_id == draft.id
    )
    delete_note = tr("Cannot delete while a managed playlist or pending creation uses this draft.")
    delete_control = (
        f'<p class="muted"{language}>{html.escape(delete_note)}</p>'
        if referenced
        else f"""
<form method="post" action="/admin/playlists/templates/delete">
  {_hidden_input("csrf_token", csrf_token)}
  {_hidden_input("template_id", str(draft.id))}
  <button class="button button-danger" type="submit"{language}>{tr("Delete local draft")}</button>
</form>
"""
    )
    visibility = (
        status_badge(tr("Hidden"), tone="warning")
        if draft.hidden
        else status_badge(tr("Draft"), tone="muted")
    )
    selected_sources = tuple(source for source in sources if source.id in draft.default_source_ids)
    eligible_sources = len(selected_sources) == len(draft.default_source_ids) and (
        any(source.enabled for source in selected_sources)
        if draft.portable_metadata is not None
        else all(source.enabled for source in selected_sources)
    )
    if referenced:
        reason = tr("This draft already has a managed Spotify destination.")
        publish = f'<p class="muted"{language}>{reason}</p>'
    elif draft.hidden:
        reason = tr("Unhide and save this draft before publishing.")
        publish = f'<p class="muted"{language}>{reason}</p>'
    elif provisioning_intent is not None:
        reason = tr("Resolve pending Spotify creation first.")
        publish = f'<p class="muted"{language}>{reason}</p>'
    elif not eligible_sources:
        reason = tr("Enable or unassign inactive sources before publishing.")
        publish = f'<p class="muted"{language}>{reason}</p>'
    elif not spotify_connected:
        reason = tr("Connect Spotify before publishing this draft.")
        publish = f'<p class="muted"{language}>{reason}</p>'
    else:
        source_fields = "".join(
            _hidden_input("source_id", str(source_id)) for source_id in draft.default_source_ids
        )
        confirm_new = tr(
            "I confirm that this creates a NEW Spotify playlist. It will NOT recover or "
            "overwrite the original Spotify destination."
        )
        imported_confirmation = (
            f"<label{language}>"
            '<input type="checkbox" name="confirm_imported_new" value="1" required>'
            f"{html.escape(confirm_new)}</label>"
            if draft.portable_metadata is not None
            else ""
        )
        publish_label = tr("Create Spotify playlist from draft")
        publish_note = tr(
            "Creates a public Spotify playlist with initial project attribution; attempts to "
            "upload the selected cover once. Later image changes require the separate Apply "
            "Spotify metadata & cover action."
        )
        publish = f"""
<form method="post" action="/admin/playlists/activate">
  {_hidden_input("csrf_token", csrf_token)}
  {_hidden_input("template_id", str(draft.id))}
  {_hidden_input("display_name", draft.display_name)}
  {_hidden_input("description", draft.description)}
  {_hidden_input("cover_id", draft.cover_id)}
  {_hidden_input("min_duration_minutes", str(draft.min_duration_seconds // 60))}
  {_hidden_input("max_duration_minutes", str(draft.max_duration_seconds // 60))}
  {source_fields}
  {imported_confirmation}
  <p class="muted"{language}>{html.escape(publish_note)}</p>
  <button class="button button-primary" type="submit"{language}>{publish_label}</button>
</form>
"""
    upload_form = _owner_cover_upload_form(
        csrf_token=csrf_token,
        target_kind="draft",
        target_id=str(draft.id),
        active_on_spotify=False,
    )
    relink = ""
    if (
        draft.portable_metadata is not None
        and not referenced
        and not draft.hidden
        and provisioning_intent is None
        and spotify_connected
    ):
        relink_label = tr("Link existing Spotify playlist (paused)")
        relink_id = tr("Existing Spotify playlist ID (22 characters; enter manually)")
        relink_confirm = tr(
            "I have checked this existing Spotify playlist ID. Verify ownership and matching "
            "playlist name, then link it locally PAUSED. Do not create a new playlist or change "
            "anything in Spotify."
        )
        relink = f"""
<form method="post" action="/admin/playlists/relink">
  {_hidden_input("csrf_token", csrf_token)}
  {_hidden_input("template_id", str(draft.id))}
  <label{language}>{html.escape(relink_id)}
    <input name="destination_id" pattern="[A-Za-z0-9]{{22}}"
           minlength="22" maxlength="22" required autocomplete="off">
  </label>
  <label{language}><input type="checkbox" name="confirm_existing" value="1" required>
    {html.escape(relink_confirm)}</label>
  <button class="button" type="submit"{language}>{relink_label}</button>
</form>
"""
    editor = (
        imported_draft_editor(draft, csrf_token)
        if draft.portable_metadata is not None
        else f"""
  <form method="post" action="/admin/playlists/templates/update">
    {_hidden_input("csrf_token", csrf_token)}
    {_hidden_input("template_id", str(draft.id))}
    {fields}
    <button class="button" type="submit"{language}>{tr("Save draft changes")}</button>
  </form>
"""
    )
    return f"""
<article class="card playlist-card">
  <div class="card-head">
    {_cover_image(draft.cover_id, draft.display_name)}
    <div>
      <h3>{html.escape(draft.display_name)}</h3>
      <p{language}>{visibility}</p>
      <p class="muted"{language}>{tr("Local ID")}: <code>{html.escape(str(draft.id))}</code></p>
    </div>
  </div>
  {portable_controls("draft", str(draft.id), draft.portable_id)}
  <details>
    <summary{language}>{tr("Edit draft settings")}</summary>
  {editor}
  {
        _ordering_form(
            "draft",
            str(draft.id),
            draft.ordering_override,
            csrf_token,
            schema_version,
            inspection_hold,
        )
    }
  {upload_form}
  </details>
  <details>
    <summary{language}>{tr("Draft management and publishing")}</summary>
  {publish}
  {relink}
  {delete_control}
  </details>
</article>
"""


def _ordering_label(current: OrderingPolicy | None) -> str:
    return (
        "Latest eligible bulletin per source first"
        if current is OrderingPolicy.LATEST_PER_SOURCE_FIRST
        else "Newest edition first"
    )


def _ordering_form(
    kind: str,
    object_id: str,
    current: OrderingPolicy | None,
    csrf: str,
    schema_version: int,
    inspection_hold: bool,
) -> str:
    language = ' lang="es"' if current_language() == "es" else ""
    label = tr(_ordering_label(current))
    if inspection_hold:
        locked = tr("Playback order: {label}. Changes locked during startup inspection.")
        return f"<p{language}>{html.escape(locked.format(label=label))}</p>"
    options = (
        ("inherit", "Default — newest edition first"),
        (OrderingPolicy.EDITION_AT_DESC.value, "Newest edition first"),
        (OrderingPolicy.LATEST_PER_SOURCE_FIRST.value, "Latest eligible bulletin per source first"),
    )
    selected = current.value if current is not None else "inherit"
    choices = "".join(
        f'<option value="{value}"{" selected" if value == selected else ""}>'
        f"{html.escape(tr(name))}</option>"
        for value, name in options
    )
    schema_note = tr(
        "If selecting a non-inherited order, accept the forward-only overlay schema v11 change. "
        "Older images require a compatible backup to roll back."
    )
    acknowledgement = (
        f'<label{language}><input type="checkbox" name="ack_schema" value="1"> '
        f"{html.escape(schema_note)}</label>"
        if schema_version < PLAYLIST_ORDERING_SCHEMA_VERSION
        else ""
    )
    note = (
        tr("Applies only to this managed playlist at its next authoritative reconciliation.")
        if kind == "managed"
        else tr("Applies to future activation of this draft, not its existing managed playlist.")
    )
    order_note = tr(
        "One latest eligible unique bulletin per source, then newest remaining editions. The "
        "episode cap still applies; incomplete catalogues cannot safely reorder existing items. "
        "Disable shuffle and custom sorting in Spotify to hear this order."
    )
    action = (
        "/admin/playlists/ordering" if kind == "managed" else "/admin/playlists/templates/ordering"
    )
    return f"""
<form method="post" action="{action}">
  {_hidden_input("csrf_token", csrf)}
  {_hidden_input("target_id", object_id)}
  <label{language}>{tr("Playback order")}<select name="ordering">{choices}</select></label>
  <p class="muted"{language}>{html.escape(note)} {html.escape(order_note)}</p>
  {acknowledgement}
  <button class="button" type="submit"{language}>{tr("Save playback order")}</button>
</form>
"""


def _playlist_policy_fields(
    *,
    display_name: str,
    description: str,
    duration_seconds: int,
    min_duration_seconds: int,
    sources: tuple[SourceDefinition, ...],
    custom_source_ids: frozenset[SourceId],
    selected_source_ids: set[SourceId],
    source_prefix: str,
    enabled: bool | None,
) -> str:
    """Render the policy fields shared by existing playlists and activation templates."""

    language = ' lang="es"' if current_language() == "es" else ""
    duration_minutes = duration_seconds // 60
    min_duration_minutes = min_duration_seconds // 60
    precision = tr(
        "Historical precision in seconds is preserved for each bound whose displayed minutes "
        "are unchanged. Changing minutes sets an exact whole-minute bound."
    )
    precision_note = (
        f'<p class="muted"{language}>{html.escape(precision)}</p>'
        if duration_seconds % 60 or min_duration_seconds % 60
        else ""
    )
    source_controls = _source_checkboxes(
        tuple(source for source in sources if source.enabled),
        custom_source_ids=custom_source_ids,
        selected=selected_source_ids,
        prefix=source_prefix,
    )
    inactive_sources = tuple(
        source for source in sources if not source.enabled and source.id in selected_source_ids
    )
    inactive_controls = ""
    if inactive_sources:
        inactive = tr(
            "Disabled sources contribute no episodes. They return automatically when "
            "re-enabled. Keep checked to retain the assignment; uncheck to permanently "
            "unassign."
        )
        inactive_controls = (
            f"<fieldset><legend{language}>{tr('Inactive assignments')}</legend>"
            f'<p class="muted"{language}>{html.escape(inactive)}</p>'
            + _source_checkboxes(
                inactive_sources,
                custom_source_ids=custom_source_ids,
                selected=selected_source_ids,
                prefix=source_prefix,
            )
            + "</fieldset>"
        )
        if enabled is False and not selected_source_ids.intersection(
            source.id for source in sources if source.enabled
        ):
            paused = tr(
                "This playlist has no enabled sources and remains paused; its Spotify "
                "destination is preserved. Enable an assigned source or select another enabled "
                "source before activating it."
            )
            inactive_controls += f'<p class="warning"{language}>{html.escape(paused)}</p>'
    enabled_control = ""
    if enabled is not None:
        checked = " checked" if enabled else ""
        enabled_control = (
            f'<label{language}><input type="checkbox" name="enabled" value="1"{checked}> '
            f"{tr('Active')}</label>"
        )
    range_note = tr("Episodes outside this inclusive range are omitted from this playlist only.")
    description_note = tr(
        "The server allows {local_limit} Unicode characters in local descriptions. "
        "To apply Spotify metadata with project attribution, use at most {spotify_limit} "
        "characters. Longer descriptions stay saved locally; shorten them before syncing "
        "metadata. Cover upload is independent."
    ).format(
        local_limit=MAX_PLAYLIST_DESCRIPTION_LENGTH,
        spotify_limit=MAX_SPOTIFY_BASE_DESCRIPTION_LENGTH,
    )
    attribution_note = tr(
        "The official app includes project attribution when Spotify metadata is explicitly "
        "applied. Saving this form does not update Spotify; a failed metadata sync does not "
        "mean it was applied."
    )
    return f"""
    <label{language}>{tr("Name")}
      <input type="text" name="display_name" required maxlength="{MAX_PLAYLIST_NAME_LENGTH}"
             value="{html.escape(display_name, quote=True)}">
    </label>
    <label{language}>{tr("Description")}
      <textarea name="description">{html.escape(description)}</textarea>
    </label>
    <p class="muted"{language}>{html.escape(description_note)}</p>
    <label class="attribution-indicator" for="attribution-{html.escape(source_prefix, quote=True)}">
      <input id="attribution-{html.escape(source_prefix, quote=True)}" type="checkbox"
             checked disabled
             aria-describedby="attribution-note-{html.escape(source_prefix, quote=True)}">
      <span{language}>{tr("News Bulletin Playlist attribution enabled")}</span>
    </label>
    <p class="muted" id="attribution-note-{html.escape(source_prefix, quote=True)}"{language}>
      {html.escape(attribution_note)}
    </p>
    <div class="duration-row">
      <label{language}>{tr("Minimum duration · minutes")}
        <input type="number" name="min_duration_minutes" required min="0" step="1"
               value="{min_duration_minutes}">
      </label>
      <label{language}>{tr("Maximum duration · minutes")}
        <input type="number" name="max_duration_minutes" required min="0" step="1"
               value="{duration_minutes}">
      </label>
    </div>
    {precision_note}
    <p class="muted"{language}>{html.escape(range_note)}</p>
    <fieldset><legend{language}>{tr("Sources")}</legend>{source_controls}</fieldset>
    {inactive_controls}
    {enabled_control}
"""


def _source_checkboxes(
    sources: tuple[SourceDefinition, ...],
    *,
    custom_source_ids: frozenset[SourceId],
    selected: set[SourceId],
    prefix: str,
) -> str:
    rows = []
    for source in sources:
        checked = " checked" if source.id in selected else ""
        control_id = f"{prefix}-{source.id}"
        safe_control_id = html.escape(control_id, quote=True)
        rows.append(
            f'<label for="{safe_control_id}">'
            f'<input id="{safe_control_id}" type="checkbox" name="source_id" '
            f'value="{html.escape(str(source.id), quote=True)}"{checked}> '
            f"{html.escape(_source_label(source))}"
            f"{' · Custom' if source.id in custom_source_ids else ''}"
            f"{' — Disabled' if not source.enabled else ''}"
            "</label>"
        )
    return "".join(rows)


def _provisioning_recovery(
    intent: ProvisioningIntent | None,
    *,
    csrf_token: str,
) -> str:
    if intent is None or intent.state is not ProvisioningState.REQUEST_STARTED:
        return ""
    language = ' lang="es"' if current_language() == "es" else ""
    recovery_note = tr(
        "A Spotify playlist creation may have succeeded before this installation saved its "
        "destination. Do not create another playlist until this is resolved."
    )
    clear_note = tr(
        "Clear only after verifying that no usable Spotify playlist needs adoption. "
        "This does not change Spotify."
    )
    return f"""
<section class="warning" aria-labelledby="provisioning-recovery-heading">
  <h2 id="provisioning-recovery-heading"{language}>
    {tr("Playlist creation needs recovery")}</h2>
  <p{language}>{html.escape(recovery_note)}</p>
  <form method="post" action="/admin/provisioning/adopt">
    {_hidden_input("csrf_token", csrf_token)}
    <label><span{language}>{tr("Existing Spotify playlist ID")}</span>
      <input type="text" name="destination_id" required minlength="22" maxlength="22">
    </label>
    <p class="muted"{language}>
      {tr("The playlist must exist and be owned by the authorized Spotify user.")}</p>
    <button class="button" type="submit"{language}>{tr("Adopt existing playlist")}</button>
  </form>
  <form method="post" action="/admin/provisioning/clear">
    {_hidden_input("csrf_token", csrf_token)}
    <p class="muted"{language}>{html.escape(clear_note)}</p>
    <button class="button button-danger" type="submit"{language}>
      {tr("Clear uncertain activation")}</button>
  </form>
</section>
"""


def _source_label(source: SourceDefinition) -> str:
    language = ",".join(str(value) for value in source.languages)
    return f"{source.display_name} ({source.origin} · {source.editorial_scope.value} · {language})"


def _owner_cover_upload_form(
    *, csrf_token: str, target_kind: str, target_id: str, active_on_spotify: bool
) -> str:
    language = ' lang="es"' if current_language() == "es" else ""
    note = (
        tr(
            "This upload only changes the selected local cover. Apply Spotify metadata "
            "& cover separately to update the published playlist."
        )
        if active_on_spotify
        else tr("This saves the custom image locally; it does not contact Spotify.")
    )
    upload_label = tr("Upload and select custom cover")
    return f"""
<form method="post" action="/admin/owner-covers/upload"
      enctype="multipart/form-data">
  {_hidden_input("csrf_token", csrf_token)}
  {_hidden_input("target_kind", target_kind)}
  {_hidden_input("target_id", target_id)}
  <label{language}>{tr("My cover image · JPEG or PNG (max 2 MiB)")}
    <input type="file" name="image" accept="image/jpeg,image/png" required>
  </label>
  <p class="muted"{language}>{html.escape(note)}</p>
  <button class="button" type="submit"{language}>{upload_label}</button>
</form>
"""


def _cover_image(cover_id: str, label: str) -> str:
    safe_id = urllib.parse.quote(cover_id, safe="")
    route = "/admin/owner-covers/" if is_uploaded_cover_id(cover_id) else "/admin/covers/"
    return (
        f'<img class="cover" src="{route}{safe_id}.jpg" '
        f'alt="Cover for {html.escape(label, quote=True)}">'
    )


def _hidden_input(name: str, value: str) -> str:
    return (
        f'<input type="hidden" name="{html.escape(name, quote=True)}" '
        f'value="{html.escape(value, quote=True)}">'
    )


def _message(kind: str, value: str | None) -> str:
    return "" if value is None else f'<p class="{kind}">{tr_html(value)}</p>'
