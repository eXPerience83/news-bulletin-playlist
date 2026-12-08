"""Server-rendered forms for reviewed Spotify source intake."""

from __future__ import annotations

import html
from zoneinfo import available_timezones

from news_bulletin_playlist.admin_web import render_admin_shell, render_lan_warning
from news_bulletin_playlist.duration_profile import profile_as_dict
from news_bulletin_playlist.models import EditorialScope, SourceOriginKind
from news_bulletin_playlist.public_release_web import public_release_selector
from news_bulletin_playlist.source_inspection import SourceInspection
from news_bulletin_playlist.source_metadata_web import source_classification_datalists
from news_bulletin_playlist.temporal_strategy_web import temporal_strategy_selector
from news_bulletin_playlist.web_locale import current_language, tr, tr_html

_PREVIEW_LIMIT = 30


def _timezone_options() -> str:
    return "".join(
        f'<option value="{html.escape(zone, quote=True)}"></option>'
        for zone in sorted(available_timezones())
    )


def render_new_source_page(*, csrf_token: str, lan_mode: bool) -> bytes:
    intake_note = tr_html(
        "Enter a Spotify show ID, URI or canonical URL. Inspection does not save a "
        "source."
    )
    body = (
        (render_lan_warning() if lan_mode else "")
        + f"""
<section class="section admin-section">
  <h2>{tr_html("Add Spotify source")}</h2>
  <p>{intake_note}</p>
  <form method="post" action="/admin/sources/inspect">
    <input type="hidden" name="csrf_token" value="{html.escape(csrf_token, quote=True)}">
    <label for="locator">{tr_html("Spotify show ID, URI or URL")}</label>
    <input id="locator" name="locator" type="text" maxlength="512" required>
    <button class="button button-primary" type="submit">{tr_html("Inspect source")}</button>
  </form>
</section>
"""
    )
    return render_admin_shell(
        title="Add source",
        active_tab="sources",
        intro="Inspect a Spotify show before creating it.",
        body_html=body,
    )


def render_source_review_page(
    report: SourceInspection, *, csrf_token: str, lan_mode: bool, audit: bool = False
) -> bytes:
    def esc(value: object) -> str:
        return html.escape(str(value), quote=True)

    rows = "".join(
        "<tr>"
        f"<td>{item.catalogue_position}</td><td>{esc(item.title)}</td>"
        f"<td>{esc(item.release_date)} ({esc(item.release_date_precision)})</td>"
        f"<td>{tr_html('Unknown') if item.duration_seconds is None else item.duration_seconds}</td>"
        f"<td>{esc(item.collection_filter_outcome)}</td>"
        f"<td>{esc(item.parser_outcome)}"
        f" <small>{tr_html("Public release")}: {esc(item.public_release_outcome.value)}</small>"
        f" <small>{esc(item.temporal_evidence or '')}"
        + (
            f" ({item.temporal_supporting_rows} {tr_html('supporting titles')})"
            if item.temporal_supporting_rows
            else ""
        )
        + "</small></td>"
        f"<td>{esc(item.edition_at) if item.edition_at else tr_html('Unset')}</td>"
        f"<td>{esc(item.timestamp_source.value) if item.timestamp_source else tr_html('Unset')}"
        "</td>"
        f"<td>{esc(item.ordering_evidence)}</td>"
        f"<td>{esc(', '.join(item.warnings)) if item.warnings else tr_html('None')}</td></tr>"
        for item in report.episodes[:_PREVIEW_LIMIT]
    )
    buckets = "".join(
        f"<li>{esc(name)}: {count}</li>"
        for name, count in profile_as_dict(report.duration_buckets).items()
    )
    observed_buckets = "".join(
        f"<li>{esc(name)}: {count}</li>"
        for name, count in profile_as_dict(report.observed_duration_buckets).items()
    )
    warnings = "".join(f"<li>{esc(value)}</li>" for value in report.warnings)
    scopes = "".join(
        f'<option value="{scope.value}">{scope.value}</option>' for scope in EditorialScope
    )
    language = ' lang="es"' if current_language() == "es" else ""
    origins = "".join(
        f'<option value="{kind.value}"{language}>{tr(kind.value.title())}</option>'
        for kind in SourceOriginKind
    )
    classification_note = tr_html(
        "Confirm these fields explicitly. Spotify hints do not set origin, scope or "
        "timezone."
    )
    timezone_note = tr_html(
        "Type to find a timezone or enter its IANA name (for example Europe/Madrid, "
        "Atlantic/Canary or UTC). Select independently of origin and language."
    )
    classification = (
        f"""
<section class="section admin-section">
  <h2>{tr_html("Operator classification")}</h2>
  <p>{classification_note}</p>
  <form method="post" action="/admin/sources/create">
    <input type="hidden" name="csrf_token" value="{esc(csrf_token)}">
    <input type="hidden" name="spotify_show_id" value="{esc(report.spotify_show_id)}">
    <label>{tr_html("Display name")} <input name="display_name" maxlength="120" required
           value="{esc(report.display_name_hint)}"></label>
    <label>{tr_html("Origin kind")} <select name="origin_kind">{origins}</select></label>
    <label>{tr_html("Origin code")} <input name="origin_code" maxlength="12"
           list="source-origin-codes" required></label>
    <label>{tr_html("Language")}
      <input name="language" list="source-language-tags" required></label>
    {source_classification_datalists()}
    <label>{tr_html("Editorial scope")} <select name="editorial_scope">{scopes}</select></label>
    <label>{tr_html("IANA timezone")} <input name="timezone" list="source-timezones"
           autocomplete="off" required></label>
    <datalist id="source-timezones">{_timezone_options()}</datalist>
    <p>{timezone_note}</p>
    {temporal_strategy_selector()}
    {public_release_selector()}
    <input type="hidden" name="parser_id" value="{esc(report.parser_id)}">
    <input type="hidden" name="collection_filter_id"
           value="{esc(report.collection_filter_id or "")}">
    <button class="button button-primary" type="submit">
      {tr_html("Validate again and add source")}</button>
  </form>
</section>
"""
        if not audit
        else ""
    )
    audit_note = tr_html("This report does not modify the source or its playlists.")
    detected = tr_html("yes" if report.temporal_supporting_rows else "no")
    coverage = report.temporal_supporting_rows / max(1, report.observed_episodes)
    audit_intro = (
        f"<p>{tr_html("Read-only audit of")} {esc(report.ownership)} "
        f"{tr_html("source")} <code>{esc(report.source_id)}</code>. "
        f"{audit_note}</p>"
        f"<p>{tr_html('Evaluated timezone')}: {esc(report.timezone)}; "
        f"{tr_html('parser')}: {esc(report.parser_id)}; "
        f"{tr_html('filter')}: {esc(report.collection_filter_id or 'none')}.</p>"
        f"<p>{tr_html("Spotify public release mode")}: {esc(report.public_release_mode.value)}.</p>"
        f"<p>{tr_html("Temporal strategy")}: {esc(report.temporal_strategy)}; "
        f"{tr_html('structure detected')}: {detected}; "
        f"{tr_html('supporting rows')}: {report.temporal_supporting_rows}; "
        f"{tr_html('coverage')}: {coverage:.0%}; "
        f"{tr_html('conflicts')}: {report.temporal_conflicts}.</p>"
        if audit
        else ""
    )
    evidence_count = tr_html(
        "Showing {shown} of {total} evidence rows.",
        shown=min(len(report.episodes), _PREVIEW_LIMIT),
        total=len(report.episodes),
    )
    publisher_hint = (
        esc(report.publisher_hint) if report.publisher_hint else tr_html("Unavailable")
    )
    language_hints = (
        esc(", ".join(report.language_hints)) if report.language_hints else tr_html("Unavailable")
    )
    public = report.public_observation
    public_evidence = (
        f"<p>{tr_html("Latest public episode")}: <code>{esc(public.episode_id)}</code>; "
        f"{tr_html('title')}: {esc(public.title)}; "
        f"{tr_html('release-date shape')}: {esc(public.release_date_shape)}; "
        f"{tr_html('release date')}: {esc(public.release_date or 'Unavailable')}.</p>"
        if public is not None
        else ""
    )
    body = (
        (render_lan_warning() if lan_mode else "")
        + f"""
<section class="section admin-section">
  {audit_intro}
  <h2>{tr_html("Provider-derived evidence")}</h2>
  <p>{tr_html("Spotify show")}: <strong>{esc(report.display_name_hint)}</strong></p>
  <p>{tr_html("Publisher hint")}: {publisher_hint}</p>
  <p>{tr_html("Language hints")}: {language_hints}</p>
  <p>{tr_html("Canonical ID")}: <code>{esc(report.spotify_show_id)}</code></p>
  <p>URI: <code>{esc(report.spotify_uri)}</code></p>
  <p><a href="{esc(report.spotify_url)}" target="_blank" rel="noopener noreferrer">
     {tr_html("Open canonical Spotify show")}</a></p>
  <p>{tr_html("Catalogue complete")}: {str(report.catalogue_complete).lower()};
     {tr_html("unknown null slots")}: {report.null_item_count};
     {tr_html("coverage proven")}: {str(report.coverage_proven).lower()};
     {tr_html("observed")}: {report.observed_episodes};
     {tr_html("accepted")}: {report.accepted_episodes};
     {tr_html("filter-rejected")}: {report.filter_rejected_count};
     {tr_html("parser fallback")}: {report.parser_fallback_count}.</p>
  <p>{tr_html("Duration known")}: {report.duration_known_count};
     {tr_html("missing")}: {report.duration_missing_count};
     {tr_html("min")}: {esc(report.min_duration_seconds)};
     {tr_html("max")}: {esc(report.max_duration_seconds)} {tr_html("seconds")}.</p>
  <h3>{tr_html("Accepted duration profile")}</h3><ul>{buckets}</ul>
  <h3>{tr_html("Observed duration profile")}</h3><ul>{observed_buckets}</ul>
  <p>{tr_html("Observed items without duration")}: {report.observed_duration_missing_count}.</p>
  <p>{tr_html("Warnings are evidence, not an ordering guarantee.")}</p><ul>{warnings}</ul>
  <p>{tr_html("Public observation")}: {esc(report.public_status)}.</p>{public_evidence}
  <p><a href="/admin/sources/inspection-report.json">{tr_html("Download inspection report")}</a></p>
  <p><a href="/admin/sources">{tr_html("Back to Sources")}</a></p>
  <p>{evidence_count}</p>
  <div class="table-scroll"><table><thead><tr><th scope="col">{tr_html("Position")}</th>
    <th scope="col">{tr_html("Title")}</th>
    <th scope="col">{tr_html("Release")}</th>
    <th scope="col">{tr_html("Seconds")}</th>
    <th scope="col">{tr_html("Filter")}</th>
    <th scope="col">{tr_html("Parser")}</th>
    <th scope="col">{tr_html("Edition")}</th>
    <th scope="col">{tr_html("Provenance")}</th>
    <th scope="col">{tr_html("Ordering")}</th>
    <th scope="col">{tr_html("Warnings")}</th></tr></thead>
    <tbody>{rows}</tbody></table></div>
</section>
{classification}
"""
    )
    return render_admin_shell(
        title="Source audit" if audit else "Review source",
        active_tab="sources",
        intro=(
            "Read-only configured source inspection."
            if audit
            else "Review bounded evidence and classify this source."
        ),
        body_html=body,
    )
