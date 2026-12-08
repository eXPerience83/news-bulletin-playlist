"""Locale boundary regression coverage for remaining administration screens."""

from __future__ import annotations

import ast
import re
from pathlib import Path

from _html import assert_valid_admin_html

from news_bulletin_playlist import web_locale
from news_bulletin_playlist.lan_admin import _lan_authorization_page
from news_bulletin_playlist.models import PublicReleaseMode, TemporalStrategy
from news_bulletin_playlist.public_release_web import public_release_selector
from news_bulletin_playlist.source_admin_web import render_new_source_page
from news_bulletin_playlist.source_metadata_web import source_classification_datalists
from news_bulletin_playlist.temporal_strategy_web import temporal_strategy_selector
from news_bulletin_playlist.web_locale import tr, tr_html


def test_catalogue_has_unique_keys_and_preserves_interpolation_fields() -> None:
    assert web_locale.__file__ is not None
    path = Path(web_locale.__file__)
    module = ast.parse(path.read_text(encoding="utf-8"))
    assignment = next(
        node
        for node in module.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "_SPANISH" for target in node.targets)
    )
    assert isinstance(assignment.value, ast.Dict)
    keys = [ast.literal_eval(key) for key in assignment.value.keys if key is not None]
    assert len(keys) == len(set(keys)) == len(assignment.value.values)
    catalogue = ast.literal_eval(assignment.value)
    for english, spanish in catalogue.items():
        assert sorted(re.findall(r"\{\w+\}", english)) == sorted(re.findall(r"\{\w+\}", spanish))


def test_html_translation_escapes_values_and_preserves_unknown_fallback() -> None:
    message = "Showing {shown} of {total} evidence rows."
    with web_locale.web_locale("es"):
        translated = tr_html(message, shown="<script>", total=2)
        assert translated == (
            '<span lang="es">Se muestran &lt;script&gt; de 2 filas de evidencia.</span>'
        )
        assert tr_html("Unknown & custom <value>") == "Unknown &amp; custom &lt;value&gt;"
    assert tr(message) == message
    assert tr_html(message, shown=1, total=2) == "Showing 1 of 2 evidence rows."


def test_selectors_and_datalists_preserve_machine_values_across_locales() -> None:
    def values(markup: str) -> list[str]:
        return re.findall(r'<option value="([^"]+)"', markup)

    with web_locale.web_locale("en"):
        english = source_classification_datalists()
        policies_en = public_release_selector(PublicReleaseMode.WALL_TIME)
        temporal_en = temporal_strategy_selector(TemporalStrategy.AUTO)
    with web_locale.web_locale("es"):
        spanish = source_classification_datalists()
        policies_es = public_release_selector(PublicReleaseMode.WALL_TIME)
        temporal_es = temporal_strategy_selector(TemporalStrategy.AUTO)
    assert values(english) == values(spanish)
    assert values(policies_en) == values(policies_es)
    assert values(temporal_en) == values(temporal_es)
    assert 'label="Spain — ES"' in english
    assert 'label="España — ES"' in spanish
    assert "Hora local en la zona horaria de la emisora" in policies_es
    assert "Solo automático (recomendado)" in temporal_es
    assert source_classification_datalists() == english


def test_spanish_intake_and_authorization_keep_routes_and_security_fields() -> None:
    with web_locale.web_locale("es"):
        intake = render_new_source_page(csrf_token="csrf<&", lan_mode=True).decode()
        authorization = _lan_authorization_page(
            authorize_url="https://accounts.spotify.com/authorize?a=1&b=2",
            csrf_token="csrf<&",
        ).decode()
    assert_valid_admin_html(intake)
    assert "Añadir emisora de Spotify" in intake
    assert "Inspeccionar emisora" in intake
    assert 'action="/admin/sources/inspect"' in intake
    assert 'name="locator" type="text" maxlength="512" required' in intake
    assert 'value="csrf&lt;&amp;"' in intake
    assert '<html lang="es">' in authorization
    assert "Completar conexión con Spotify" in authorization
    assert 'action="/admin/spotify/manual-callback"' in authorization
    assert 'name="callback_url" type="url" required' in authorization
    assert 'href="https://accounts.spotify.com/authorize?a=1&amp;b=2"' in authorization
    assert 'value="csrf&lt;&amp;"' in authorization
