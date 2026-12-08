"""Shared source policy selector, independent of semantic title capabilities."""

from news_bulletin_playlist.models import PublicReleaseMode
from news_bulletin_playlist.web_locale import current_language, tr, tr_html

PUBLIC_RELEASE_MODE_LABELS = {
    PublicReleaseMode.INSTANT: "Instant (recommended)",
    PublicReleaseMode.WALL_TIME: "Wall time in source timezone",
    PublicReleaseMode.DISABLED: "Disabled",
}


def public_release_selector(selected: PublicReleaseMode = PublicReleaseMode.INSTANT) -> str:
    language = ' lang="es"' if current_language() == "es" else ""
    options = "".join(
        f'<option value="{mode.value}"'
        f"{' selected' if mode is selected else ''}>{tr(label)}</option>"
        for mode, label in PUBLIC_RELEASE_MODE_LABELS.items()
    )
    note = tr_html(
        "Instant: Use the timezone/offset encoded by Spotify. Wall time: Treat Spotify's "
        "written date and clock as local time in this source's timezone. Disabled: Do not "
        "use Spotify public release time for exact chronology."
    )
    return (
        f"<label>{tr_html('Spotify public release time')} "
        f'<select name="public_release_mode"{language}>{options}</select></label>'
        f"<p>{note}</p>"
    )
