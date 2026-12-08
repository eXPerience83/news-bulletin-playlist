"""Native source metadata suggestions backed by packaged CLDR data."""

from __future__ import annotations

import html
import re
from functools import cache

from babel import Locale, localedata

from news_bulletin_playlist.web_locale import current_language, tr_html

_LANGUAGE_TAG = re.compile(r"[a-z]{2,3}(?:_(?:[A-Z]{2}|[0-9]{3}))?")


def _options(labels: dict[str, str]) -> str:
    return "".join(
        f'<option value="{html.escape(code, quote=True)}" '
        f'label="{html.escape(label, quote=True)} — {html.escape(code, quote=True)}"></option>'
        for code, label in sorted(labels.items())
    )


@cache
def _source_classification_options(locale: str) -> str:
    """Offer suggestions only; server-side validation and submitted values are unchanged."""
    english = Locale("en")
    display = Locale(locale)
    origins = {
        code: str(display.territories.get(code, label))
        for code, label in english.territories.items()
        if isinstance(code, str)
        and re.fullmatch(r"[A-Z]{2}", code)
        and code != "ZZ"
        and isinstance(label, str)
    }
    languages = {
        code.replace("_", "-"): str(display.languages.get(code, label))
        for code, label in english.languages.items()
        if isinstance(code, str) and _LANGUAGE_TAG.fullmatch(code) and isinstance(label, str)
    }
    for identifier in localedata.locale_identifiers():
        if "_" not in identifier or not _LANGUAGE_TAG.fullmatch(identifier):
            continue
        language, territory = identifier.split("_")
        language_name = languages.get(language)
        territory_name = english.territories.get(territory)
        if language_name is not None and isinstance(territory_name, str):
            display_territory = display.territories.get(territory, territory_name)
            languages.setdefault(
                f"{language}-{territory}", f"{language_name} ({display_territory})"
            )
    return (
        f'<datalist id="source-origin-codes">{_options(origins)}</datalist>'
        f'<datalist id="source-language-tags">{_options(languages)}</datalist>'
    )


def source_classification_datalists() -> str:
    """Keep cached suggestion codes independent of the current UI language."""
    note = tr_html(
        "Choose origin kind explicitly, then search country or territory names "
        "or enter an institution code. Language suggestions use language and optional region "
        "tags; you can also type a valid tag. Neither field sets the timezone."
    )
    return _source_classification_options(current_language()) + f'<p class="muted">{note}</p>'
