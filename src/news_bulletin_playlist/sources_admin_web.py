"""Sources administration rendering helpers."""

from __future__ import annotations

import html
import urllib.parse

from news_bulletin_playlist.admin_web import render_admin_shell, render_lan_warning
from news_bulletin_playlist.catalog import BUILTIN_CATALOG, BuiltInCatalog
from news_bulletin_playlist.engine import EngineCycleResult, SourceCycleOutcome
from news_bulletin_playlist.managed_admin import ManagedAdminSnapshot
from news_bulletin_playlist.managed_state import (
    InstalledSource,
    ManagedSource,
    ManagedState,
    effective_sources,
)
from news_bulletin_playlist.models import (
    EditorialScope,
    SourceDefinition,
    SourceId,
    SourceOriginKind,
)
from news_bulletin_playlist.public_release_web import public_release_selector
from news_bulletin_playlist.source_admin import (
    MAX_SOURCE_AUDIT_BATCH_SOURCES,
    source_disable_blockers,
)
from news_bulletin_playlist.source_metadata_web import source_classification_datalists
from news_bulletin_playlist.temporal_strategy_web import (
    TEMPORAL_STRATEGY_LABELS,
    temporal_strategy_selector,
)
from news_bulletin_playlist.web_locale import current_language, tr, tr_html
from news_bulletin_playlist.web_ui import status_badge

RETIRED_SOURCE_PAGE_SIZE = 25


def render_sources_page(
    *,
    snapshot: ManagedAdminSnapshot,
    state: ManagedState,
    catalog: BuiltInCatalog,
    last_cycle: EngineCycleResult | None,
    lan_mode: bool,
    csrf_token: str,
    notice: str | None = None,
    provider_available: bool = True,
    owner_catalog_editable: bool = False,
    inspection_hold: bool = False,
    retired_source_ids: tuple[SourceId, ...] = (),
    retired_page: int = 1,
) -> bytes:
    """Show installed sources separately from downloadable, uninstalled examples."""
    language = ' lang="es"' if current_language() == "es" else ""
    editing_enabled = provider_available and not inspection_hold
    current = effective_sources(catalog, state)
    installed_shows = {
        ref.external_id
        for source in current
        for ref in source.external_references
        if ref.system == "spotify" and ref.resource_type == "show"
    }
    examples = tuple(
        source
        for source in BUILTIN_CATALOG.sources
        if source.external_references[0].external_id not in installed_shows
    )
    examples_html = "".join(
        "<li>"
        + html.escape(source.display_name)
        + ' — <a href="/admin/sources/preset.json?source_id='
        + urllib.parse.quote(str(source.id), safe="")
        + f'"{language}>{tr("Download source preset (JSON)")}</a></li>'
        for source in examples
    )
    examples_note = tr(
        "These examples are not installed or queried automatically. "
        "Download a source preset, then use Import sources to preview and "
        "explicitly install it. No Spotify authorization is required."
    )
    examples_section = (
        '<section class="section admin-section" aria-labelledby="source-examples-heading">'
        f'<h2 id="source-examples-heading"{language}>{tr("Available source examples")}</h2>'
        f'<p class="muted"{language}>{html.escape(examples_note)}</p>'
        + (
            f"<ul>{examples_html}</ul>"
            if examples
            else f'<p class="muted"{language}>{tr("All examples already installed.")}</p>'
        )
        + "</section>"
    )
    safe_csrf = html.escape(csrf_token, quote=True)
    export_note = tr(
        "Download portable source configuration, including disabled sources. "
        "This download does not contact Spotify."
    )
    empty_export_note = tr("No sources are available to export. Add a source first.")
    export_control = (
        f'<a class="button" href="/admin/sources/export.json"{language}>'
        f"{tr('Export all sources')}</a>"
        f'<p class="muted"{language}>{html.escape(export_note)}</p>'
        if catalog.sources or state.sources
        else f'<p class="muted"{language}>{html.escape(empty_export_note)}</p>'
    )
    add_source = (
        f'<p><a class="button button-primary" href="/admin/sources/new"{language}>'
        f"{tr('Add source')}</a></p>"
        if editing_enabled
        else ""
    )
    audit_note = tr("Audits can inspect up to {count} sources.").format(
        count=MAX_SOURCE_AUDIT_BATCH_SOURCES
    )
    audits = (
        '<form method="post" action="/admin/sources/audits/export">'
        f'<input type="hidden" name="csrf_token" value="{safe_csrf}">'
        f'<button class="button" type="submit"{language}>{tr("Export all audits")}</button></form>'
        f'<p class="muted"{language}>{html.escape(audit_note)}</p>'
        if editing_enabled
        else ""
    )
    table = _sources_table(
        snapshot,
        catalog,
        state,
        last_cycle,
        csrf_token,
        provider_available=editing_enabled,
        owner_catalog_editable=owner_catalog_editable,
    )
    source_counts = tr(
        "{catalog_count} owner, {custom_count} custom"
        if owner_catalog_editable
        else "{catalog_count} built-in, {custom_count} custom"
    ).format(catalog_count=len(catalog.sources), custom_count=len(state.sources))
    retired_section = ""
    if retired_source_ids and owner_catalog_editable:
        total_pages = (len(retired_source_ids) + RETIRED_SOURCE_PAGE_SIZE - 1) // (
            RETIRED_SOURCE_PAGE_SIZE
        )
        start = (retired_page - 1) * RETIRED_SOURCE_PAGE_SIZE
        shown = retired_source_ids[start : start + RETIRED_SOURCE_PAGE_SIZE]
        navigation = (
            f'<a href="/admin/sources?retired_page={retired_page - 1}">'
            f'{tr_html("Previous IDs")}</a> '
            if retired_page > 1
            else ""
        )
        navigation += tr_html("Page {page} of {total}.", page=retired_page, total=total_pages) + " "
        if retired_page < total_pages:
            navigation += (
                f'<a href="/admin/sources?retired_page={retired_page + 1}">'
                f'{tr_html("Next IDs")}</a>'
            )
        cleanup_note = tr_html("Cleanup locked during inspection hold")
        rows = "".join(
            "<li><code>"
            + html.escape(str(source_id))
            + "</code>"
            + (
                '<form method="post" action="/admin/sources/retired/cleanup">'
                f'<input type="hidden" name="csrf_token" value="{safe_csrf}">'
                f'<input type="hidden" name="source_id" '
                f'value="{html.escape(str(source_id), quote=True)}">'
                f'<input type="hidden" name="retired_page" value="{retired_page}">'
                f'<button class="button" type="submit">{tr_html("Retry local cleanup")}</button>'
                "</form>"
                if not inspection_hold
                else f'<span class="muted">{cleanup_note}</span>'
            )
            + "</li>"
            for source_id in shown
        )
        retired_note = tr_html(
            "{count} permanently reserved source IDs. After an interrupted deletion, retry "
            "clearing their local SQLite episode/detector journals. This does not contact "
            "Spotify or reuse IDs. Cleanup is idempotent; completed IDs remain listed.",
            count=len(retired_source_ids),
        )
        retired_section = (
            '<section class="section admin-section" aria-labelledby="retired-source-heading">'
            f'<h2 id="retired-source-heading">{tr_html("Retired source maintenance")}</h2>'
            f"<p>{retired_note}</p>"
            f'<nav aria-label="{tr('Retired source pages')}"{language}>{navigation}</nav>'
            f"<ul>{rows}</ul>"
            "</section>"
        )
    hold_note = tr(
        "Startup inspection hold is active. Source edits, imports, enable/disable controls "
        "and audits are locked. Spotify writes are disabled."
    )
    classification_note = tr(
        "Provider origin, editorial scope and language are separate; an institutional "
        "origin need not be a country."
    )
    body = "".join(
        (
            render_lan_warning() if lan_mode else "",
            (
                f'<div class="notice" role="status"{language}>{html.escape(hold_note)}</div>'
                if inspection_hold
                else ""
            ),
            f'<div class="notice">{tr_html(notice)}</div>' if notice else "",
            f"""
<section class="section admin-section" aria-labelledby="source-catalog-heading">
  <div class="section-head">
    <div>
      <p class="eyebrow"{language}>{tr("Catalogue")}</p>
      <h2 id="source-catalog-heading"{language}>{tr("Broadcasters and sources")}</h2>
    </div>
    <p class="section-note"{language}>{html.escape(source_counts)}</p>
  </div>
  {add_source}
  <p><a class="button" href="/admin/sources/import"{language}>{tr("Import sources")}</a></p>
  {export_control}
  {audits}
  <p class="muted"{language}>{html.escape(classification_note)}</p>
  {table}
</section>
{retired_section}
{examples_section}
""",
        )
    )
    return render_admin_shell(
        title="Sources",
        active_tab="sources",
        intro=(
            "Inspect the broadcasters and Spotify-first news sources available to playlist "
            "policies."
        ),
        body_html=body,
    )


def _sources_table(
    snapshot: ManagedAdminSnapshot,
    catalog: BuiltInCatalog,
    state: ManagedState,
    last_cycle: EngineCycleResult | None,
    csrf_token: str,
    *,
    provider_available: bool = True,
    owner_catalog_editable: bool = False,
) -> str:
    language = ' lang="es"' if current_language() == "es" else ""
    source_outcomes = (
        {} if last_cycle is None else {outcome.source_id: outcome for outcome in last_cycle.sources}
    )
    sources = effective_sources(catalog, state)
    built_in_ids = {source.id for source in catalog.sources}
    used_by: dict[SourceId, list[str]] = {source.id: [] for source in sources}
    for playlist in snapshot.managed:
        for source_id in playlist.source_ids:
            used_by.setdefault(source_id, []).append(playlist.display_name)
    rows = []
    for source in sources:
        playlists = ", ".join(used_by.get(source.id, []))
        playlists_html = (
            html.escape(playlists) if playlists else f"<span{language}>{tr('Not used')}</span>"
        )
        show_id = next(
            reference.external_id
            for reference in source.external_references
            if reference.system == "spotify" and reference.resource_type == "show"
        )
        spotify_link = f"https://open.spotify.com/show/{show_id}"
        health = _source_health_badge(source_outcomes.get(source.id), enabled=source.enabled)
        ownership = (
            "Owner-managed"
            if owner_catalog_editable and source.id in built_in_ids
            else ("Built-in" if source.id in built_in_ids else "Custom")
        )
        state_label = (
            "Image-owned"
            if source.id in built_in_ids and not owner_catalog_editable
            else ("Enabled" if source.enabled else "Disabled")
        )
        controls = ""
        safe_id = html.escape(str(source.id), quote=True)
        safe_csrf = html.escape(csrf_token, quote=True)
        export_query = html.escape(urllib.parse.urlencode({"source_id": source.id}), quote=True)
        controls += (
            f'<a href="/admin/sources/export.json?{export_query}"{language}>'
            f"{tr('Export source')}</a>"
        )
        if provider_available:
            controls += (
                '<form method="post" action="/admin/sources/audit">'
                f'<input type="hidden" name="csrf_token" value="{safe_csrf}">'
                f'<input type="hidden" name="source_id" value="{safe_id}">'
                f'<button class="button" type="submit"{language}>{tr("Audit")}</button></form>'
            )
        else:
            edit_note = tr("Connect Spotify to edit source settings.")
            controls += f'<p class="muted"{language}>{html.escape(edit_note)}</p>'
        if provider_available and source.id in built_in_ids:
            label = "Edit metadata" if owner_catalog_editable else "Edit public release time"
            controls += (
                f'<a href="/admin/sources/edit?source_id={safe_id}"{language}>{tr(label)}</a>'
            )
            if owner_catalog_editable:
                controls += (
                    f'<a href="/admin/sources/delete?source_id={safe_id}"{language}>'
                    f"{tr('Delete')}</a>"
                )
        if provider_available and (owner_catalog_editable or source.id not in built_in_ids):
            next_enabled = not source.enabled
            verb = "Enable" if next_enabled else "Disable"
            if source.id not in built_in_ids:
                controls += (
                    f'<a href="/admin/sources/edit?source_id={safe_id}"{language}>{tr("Edit")}</a>'
                )
            blocked = (
                source_disable_blockers(
                    source.id,
                    sources=sources,
                    playlists=snapshot.managed,
                    provisioning_intent=snapshot.provisioning_intent,
                )
                if source.enabled
                else ()
            )
            if blocked:
                blocked_note = tr(
                    "Cannot disable: {playlists} would have no enabled sources. "
                    "Add another enabled source or pause the active playlists first; "
                    "resolve any pending activation."
                ).format(playlists=", ".join(blocked))
                controls += (
                    '<details class="source-action-disclosure">'
                    f"<summary{language}>{tr('Cannot disable')}</summary>"
                    f"<p{language}>{html.escape(blocked_note)}</p></details>"
                )
            else:
                if not next_enabled and used_by.get(source.id):
                    impact_note = tr(
                        "Disable affects: {playlists}. This source stops contributing "
                        "episodes at the next reconciliation; its episodes may be removed from "
                        "Spotify. Playlists continue updating with their remaining enabled "
                        "sources. Assignments are kept and return automatically on Enable."
                    ).format(playlists=", ".join(used_by[source.id]))
                    controls += (
                        '<details class="source-action-disclosure">'
                        f"<summary{language}>{tr('Disable impact')}</summary>"
                        f"<p{language}>{html.escape(impact_note)}</p></details>"
                    )
                controls += (
                    '<form method="post" action="/admin/sources/set-enabled">'
                    f'<input type="hidden" name="csrf_token" value="{safe_csrf}">'
                    f'<input type="hidden" name="source_id" value="{safe_id}">'
                    f'<input type="hidden" name="enabled" value="{int(next_enabled)}">'
                    f'<button class="button" type="submit"{language}>{tr(verb)}</button></form>'
                )
            pending = (
                snapshot.provisioning_intent is not None
                and source.id in snapshot.provisioning_intent.source_ids
            )
            if source.id not in built_in_ids:
                if used_by.get(source.id) or pending:
                    controls += f'<p class="muted"{language}>{tr("Unassign before deletion.")}</p>'
                else:
                    controls += (
                        f'<a href="/admin/sources/delete?source_id={safe_id}"{language}>'
                        f"{tr('Delete')}</a>"
                    )
        rows.append(
            "<tr>"
            f"<td>{html.escape(source.display_name)} "
            f'<a href="{html.escape(spotify_link, quote=True)}" '
            'target="_blank" rel="noopener noreferrer">Spotify</a></td>'
            f"<td>{html.escape(str(source.origin))}</td>"
            f"<td><code>{html.escape(source.editorial_scope.value)}</code></td>"
            f"<td>{html.escape(', '.join(str(value) for value in source.languages))}</td>"
            f"<td{language}>{health}</td>"
            f"<td><span{language}>{tr(state_label)}</span>"
            f"<br>{tr_html(TEMPORAL_STRATEGY_LABELS[source.temporal_strategy])}"
            f"<br><span{language}>{tr('Public release')}:</span> {source.public_release_mode.value}"
            "</td>"
            f"<td>{playlists_html}</td>"
            f"<td{language}>{status_badge(tr(ownership), tone='muted')}</td>"
            f'<td class="source-actions-cell"><div class="source-actions">{controls}</div></td>'
            "</tr>"
        )
    return (
        '<div class="card table-card"><div class="table-scroll">'
        "<table><thead><tr>"
        + "".join(
            f'<th scope="col"{language}>{tr(heading)}</th>'
            for heading in (
                "Source",
                "Origin",
                "Scope",
                "Language",
                "Health",
                "State",
                "Used by",
                "Ownership",
                "Actions",
            )
        )
        + "</tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div></div>"
    )


def render_edit_source_page(
    source: ManagedSource,
    *,
    used_by: tuple[str, ...],
    csrf_token: str,
    lan_mode: bool,
) -> bytes:
    def esc(value: object) -> str:
        return html.escape(str(value), quote=True)

    classifications_note = ""
    if isinstance(source, InstalledSource):
        classification_summary = tr_html(
            "Additional languages: {languages}; countries: {countries}. "
            "These are preserved when saving.",
            languages=", ".join(source.languages[1:]) or tr("none"),
            countries=", ".join(source.countries) or tr("none"),
        )
        classifications_note = f'<p class="muted">{classification_summary}</p>'
    language = ' lang="es"' if current_language() == "es" else ""
    origins = "".join(
        f'<option value="{kind.value}"'
        f"{' selected' if kind is source.origin.kind else ''}{language}>"
        f"{tr(kind.value.title())}</option>"
        for kind in SourceOriginKind
    )
    scopes = "".join(
        f'<option value="{scope.value}"'
        f"{' selected' if scope is source.editorial_scope else ''}>{scope.value}</option>"
        for scope in EditorialScope
    )
    temporal_note = tr_html(
        "Temporal changes apply at the next normal catalogue refresh. Saving does not "
        "force a Spotify request."
    )
    body = (
        (render_lan_warning() if lan_mode else "")
        + f"""
<section class="section admin-section">
  <h2>{tr_html("Edit installation source")}</h2>
  <p>{tr_html("Source ID")}: <code>{esc(source.id)}</code></p>
  <p>{tr_html("Spotify show ID")}: <code>{esc(source.spotify_show_id)}</code>
     <a href="https://open.spotify.com/show/{esc(source.spotify_show_id)}"
        target="_blank" rel="noopener noreferrer">{tr_html("Open in Spotify")}</a></p>
  <p>{tr_html("Timezone")}: {esc(source.timezone)}; {tr_html("parser")}: {esc(source.parser_id)};
     {tr_html("filter")}: {esc(source.collection_filter_id or "none")};
     {tr_html("state")}: {tr_html("Enabled" if source.enabled else "Disabled")}.</p>
  <p>{tr_html("Used by")}: {esc(", ".join(used_by)) if used_by else tr_html("Not used")}</p>
  <p class="muted">{tr_html("Show identity and timezone cannot be changed here.")}</p>
  <form method="post" action="/admin/sources/update">
    <input type="hidden" name="csrf_token" value="{esc(csrf_token)}">
    <input type="hidden" name="source_id" value="{esc(source.id)}">
    <label>{tr_html("Display name")} <input name="display_name" maxlength="120" required
           value="{esc(source.display_name)}"></label>
    <label>{tr_html("Origin kind")} <select name="origin_kind">{origins}</select></label>
    <label>{tr_html("Origin code")} <input name="origin_code" maxlength="12"
           list="source-origin-codes" required value="{esc(source.origin.code)}"></label>
    <label>{tr_html("Primary language")} <input name="language" list="source-language-tags"
           required value="{esc(source.language)}"></label>
    {source_classification_datalists()}
    {classifications_note}
    <label>{tr_html("Editorial scope")} <select name="editorial_scope">{scopes}</select></label>
    {temporal_strategy_selector(source.temporal_strategy)}
    {public_release_selector(source.public_release_mode)}
    <p class="muted">{temporal_note}</p>
    <button class="button button-primary" type="submit">{tr_html("Save source")}</button>
  </form>
</section>
"""
    )
    return render_admin_shell(
        title="Edit source",
        active_tab="sources",
        intro="Edit installation-owned source metadata.",
        body_html=body,
    )


def render_delete_source_page(
    source: ManagedSource,
    *,
    used_by: tuple[str, ...],
    pending: bool,
    csrf_token: str,
    lan_mode: bool,
) -> bytes:
    """Show current references, without treating this GET as deletion authorization."""
    safe_name = html.escape(source.display_name)
    safe_id = html.escape(str(source.id), quote=True)
    safe_show = html.escape(source.spotify_show_id, quote=True)
    references = html.escape(", ".join(used_by)) if used_by else tr_html("Not used")
    pending_text = tr_html("Pending playlist activation" if pending else "None")
    blocked = bool(used_by) or pending
    blocked_note = tr_html(
        "Unassign this source from every playlist and resolve pending activation before "
        "deletion."
    )
    action = (
        f'<p class="warning">{blocked_note}</p>'
        if blocked
        else f"""
<form method="post" action="/admin/sources/delete">
  <input type="hidden" name="csrf_token" value="{html.escape(csrf_token, quote=True)}">
  <input type="hidden" name="source_id" value="{safe_id}">
  <button class="button button-danger" type="submit">{tr_html("Delete custom source")}</button>
</form>"""
    )
    deletion_note = tr_html(
        "This removes the installation-owned custom definition, current accepted "
        "catalogue, source refresh state and public detector state. It does not delete "
        "the Spotify show, Spotify playlists, playlist definitions, 30-day "
        "accepted-episode research history, diagnostic history or authorization."
    )
    body = (
        (render_lan_warning() if lan_mode else "")
        + f"""
<section class="section admin-section">
  <h2>{tr_html("Delete custom source")}</h2>
  <p>{safe_name} · <code>{safe_id}</code> ·
     {tr_html("Enabled" if source.enabled else "Disabled")}</p>
  <p><a href="https://open.spotify.com/show/{safe_show}" target="_blank"
        rel="noopener noreferrer">{tr_html("Open Spotify show")}</a></p>
  <p>{tr_html("Used by")}: {references}. {tr_html("Pending activation")}: {pending_text}.</p>
  <p>{deletion_note}</p>
  {action}
</section>"""
    )
    return render_admin_shell(
        title="Delete source",
        active_tab="sources",
        intro="Confirm local source deletion.",
        body_html=body,
    )


def _source_health_badge(outcome: SourceCycleOutcome | None, *, enabled: bool = True) -> str:
    if not enabled:
        return status_badge(tr("Disabled"), tone="muted")
    if outcome is None:
        return status_badge(tr("No cycle data"), tone="muted")
    if outcome.ok:
        return status_badge(tr("Healthy"), tone="success")
    return status_badge(tr("Failed"), tone="danger")


def render_builtin_public_release_page(
    source: SourceDefinition, *, csrf_token: str, lan_mode: bool
) -> bytes:
    """Edit only the installation-owned public policy overlay of an image-owned source."""
    esc = html.escape
    policy_note = tr_html(
        "Changes apply at the next normal catalogue refresh. Saving makes no Spotify "
        "requests. Already accepted public instants are retained in history; Disabled "
        "suspends their use."
    )
    body = (
        (render_lan_warning() if lan_mode else "")
        + f"""
<section class="section admin-section">
  <h2>{tr_html("Spotify public release time")}</h2>
  <p>{esc(source.display_name)}; {tr_html("timezone")}: {esc(str(source.timezone))}.</p>
  <p>{tr_html("Title time detection (read-only)")}:
     {tr_html(TEMPORAL_STRATEGY_LABELS[source.temporal_strategy])}.</p>
  <form method="post" action="/admin/sources/public-release-mode">
    <input type="hidden" name="csrf_token" value="{esc(csrf_token, quote=True)}">
    <input type="hidden" name="source_id" value="{esc(str(source.id), quote=True)}">
    {public_release_selector(source.public_release_mode)}
    <p>{policy_note}</p>
    <button class="button button-primary" type="submit">{tr_html("Save source")}</button>
  </form>
</section>
"""
    )
    return render_admin_shell(
        title="Edit source",
        active_tab="sources",
        intro="Configure public release interpretation for this built-in source.",
        body_html=body,
    )
