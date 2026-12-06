"""Small HTML controls for offline portable playlist downloads."""

import html
import urllib.parse

from news_bulletin_playlist.admin_web import render_admin_shell
from news_bulletin_playlist.web_locale import current_language, tr


def portable_controls(kind: str, object_id: str, identity: str | None) -> str:
    language = ' lang="es"' if current_language() == "es" else ""
    query = urllib.parse.urlencode({"kind": kind, "id": object_id})
    if not identity:
        label = html.escape(tr("Prepare portable export identity"))
        return (
            f'<p><a class="button" href="/admin/playlists/portable/prepare?'
            f'{html.escape(query, quote=True)}"{language}>{label}</a></p>'
        )
    v3_query = urllib.parse.urlencode({"kind": kind, "id": object_id, "version": 3})
    label = html.escape(tr("Export complete ZIP v3"))
    return (
        f'<p><a class="button" href="/admin/playlists/export.zip?'
        f'{html.escape(v3_query, quote=True)}"{language}>{label}</a></p>'
    )


def render_identity_confirmation(
    kind: str, object_id: str, fingerprint: str, schema: int, identity: str | None, csrf: str
) -> bytes:
    def hidden(name: str, value: str) -> str:
        return f'<input type="hidden" name="{name}" value="{html.escape(value, quote=True)}">'

    language = ' lang="es"' if current_language() == "es" else ""
    if identity:
        body = portable_controls(kind, object_id, identity)
    else:
        fields = "".join(
            hidden(k, v)
            for k, v in {
                "kind": kind,
                "id": object_id,
                "fingerprint": fingerprint,
                "csrf_token": csrf,
            }.items()
        )
        ack_note = tr(
            "Adopt managed-state v9. Older images cannot read this state; rollback may require "
            "restoring a compatible complete backup."
        )
        acknowledgement = (
            f'<label{language}><input type="checkbox" name="ack_v9" value="yes" required>'
            f" {html.escape(ack_note)}</label>"
            if schema < 9
            else ""
        )
        prepare_note = tr("Prepare a persistent UUIDv4 for {kind}").format(kind=kind)
        local_note = tr(
            "This writes local configuration only. It does not change Spotify. A portable ZIP "
            "is not a production backup."
        )
        body = f"""<p{language}>{html.escape(prepare_note)}
<code>{html.escape(object_id)}</code>.</p>
<p{language}>{html.escape(local_note)}</p>
<form method="post" action="/admin/playlists/portable/prepare">
{fields}{acknowledgement}
<label{language}><input type="checkbox" name="confirm" value="yes" required>
{tr("Confirm identity preparation")}</label>
<button class="button button-primary" type="submit"{language}>
{tr("Prepare identity")}</button></form>"""
    return render_admin_shell(
        title="Portable playlist identity",
        active_tab="playlists",
        intro="Identity preparation is separate from downloading configuration.",
        body_html=body,
    )
