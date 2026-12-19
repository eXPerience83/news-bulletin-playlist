"""Shared server-rendered presentation primitives for the Web UI."""

from __future__ import annotations

import html
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from http.cookies import CookieError, SimpleCookie
from typing import Literal
from urllib.parse import parse_qs

from news_bulletin_playlist.persistence import PlaylistOverflow
from news_bulletin_playlist.web_locale import LANGUAGE_LABELS, current_language, tr, web_locale

BadgeTone = Literal["accent", "danger", "muted", "success", "warning"]

_THEME_COOKIE = "news_playlist_theme"
_LANGUAGE_COOKIE = "news_playlist_language"
_THEME_LABELS = {
    "system": "System",
    "light": "Light",
    "dark": "Dark classic",
    "green": "Dark green",
}
_THEME_VIEWS = {
    "status": "/",
    "login": "/admin/login",
    "credentials": "/admin/credentials/setup",
    "credentials-change": "/admin/credentials/change",
    "playlists": "/admin/",
    "sources": "/admin/sources",
    "diagnostics": "/admin/diagnostics",
    "settings": "/admin/settings",
}
_CURRENT_THEME: ContextVar[str] = ContextVar("news_playlist_theme", default="system")


def playlist_overflow_warning(overflow: PlaylistOverflow) -> str:
    count = str(overflow.observed_count)
    if overflow.observed_count == 2**31 - 1:
        count = ">100"
    state = {
        "pending": tr("Cleanup pending"),
        "attempted": tr("Cleanup attempted"),
        "blocked": tr("Cleanup blocked"),
    }[overflow.cleanup_state]
    return tr("Spotify playlist exceeds 100 items: {count} reported at {time}. {state}.").format(
        count=count, time=overflow.observed_at.isoformat(timespec="seconds"), state=state
    )


@contextmanager
def web_preferences(cookie_header: str | None) -> Iterator[None]:
    """Scope allow-listed browser preferences to one request."""
    theme = "system"
    language = None
    if cookie_header:
        cookie = SimpleCookie()
        try:
            cookie.load(cookie_header)
        except CookieError:
            pass
        else:
            item = cookie.get(_THEME_COOKIE)
            if item is not None and item.value in _THEME_LABELS:
                theme = item.value
            locale = cookie.get(_LANGUAGE_COOKIE)
            if locale is not None:
                language = locale.value
    token = _CURRENT_THEME.set(theme)
    try:
        with web_locale(language):
            yield
    finally:
        _CURRENT_THEME.reset(token)


def appearance_selection(query: str) -> tuple[str, str]:
    """Validate a browser preference and return a fixed local redirect and cookie."""
    if len(query) > 128:
        raise ValueError("Invalid appearance selection")
    values = parse_qs(query, keep_blank_values=True, strict_parsing=True, max_num_fields=2)
    if any(len(items) != 1 for items in values.values()):
        raise ValueError("Invalid appearance selection")
    if set(values) == {"theme", "view"} and values["theme"][0] in _THEME_LABELS:
        name, value = _THEME_COOKIE, values["theme"][0]
    elif set(values) == {"language", "view"} and values["language"][0] in LANGUAGE_LABELS:
        name, value = _LANGUAGE_COOKIE, values["language"][0]
    else:
        raise ValueError("Invalid appearance selection")
    view = values["view"][0]
    if view not in _THEME_VIEWS:
        raise ValueError("Invalid appearance selection")
    cookie = f"{name}={value}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Lax"
    return _THEME_VIEWS[view], cookie


def render_preferences(view: str) -> str:
    """Render keyboard-accessible selectors with fixed destinations."""
    if view not in _THEME_VIEWS:
        raise ValueError("Invalid appearance view")
    theme = _CURRENT_THEME.get()
    language = current_language()
    selected = tr("selected")
    themes = "".join(
        f'<li><a href="/appearance?theme={key}&amp;view={view}">{tr(label)}</a></li>'
        if key != theme
        else f"<li><strong>{tr(label)} ({selected})</strong></li>"
        for key, label in _THEME_LABELS.items()
    )
    languages = "".join(
        f'<li><a href="/appearance?language={key}&amp;view={view}" lang="{key}">{label}</a></li>'
        if key != language
        else f'<li><strong><span lang="{key}">{label}</span> ({selected})</strong></li>'
        for key, label in LANGUAGE_LABELS.items()
    )
    return (
        '<div class="theme-bar"><details class="theme-picker">'
        f"<summary>{tr('Theme')}: {tr(_THEME_LABELS[theme])}</summary>"
        f"<ul>{themes}</ul></details>"
        '<details class="theme-picker">'
        f"<summary>{tr('Language')}: {LANGUAGE_LABELS[language]}</summary>"
        f"<ul>{languages}</ul></details></div>"
    )


WEB_UI_STYLES = """
:root {
  color-scheme: dark;
  --bg: #0b0d12;
  --bg-soft: #10131a;
  --surface: #151925;
  --surface-raised: #1b2030;
  --surface-hover: #22283a;
  --border: rgba(255, 255, 255, 0.09);
  --border-strong: #6c7890;
  --text: #f5f7fb;
  --text-muted: #b0b9cb;
  --accent: #8b7cff;
  --accent-strong: #a79cff;
  --accent-soft: #30284e;
  --success: #67d4e8;
  --success-soft: #19343e;
  --warning: #f3b65d;
  --warning-soft: #3c3020;
  --danger: #ff758f;
  --danger-soft: #412634;
  --shadow: 0 22px 60px rgba(0, 0, 0, 0.28);
  font-family:
    Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  --muted-soft: #293142;
  --primary-text: #0d0e13;
}

* {
  box-sizing: border-box;
}

html {
  background: var(--bg);
}

body {
  min-height: 100vh;
  margin: 0;
  color: var(--text);
  background:
    radial-gradient(circle at 12% 0%, rgba(139, 124, 255, 0.13), transparent 34rem),
    radial-gradient(circle at 90% 12%, rgba(103, 212, 232, 0.08), transparent 28rem),
    var(--bg);
  line-height: 1.5;
}

a {
  color: inherit;
}

a:focus-visible,
button:focus-visible,
input:focus-visible,
select:focus-visible,
textarea:focus-visible {
  outline: 3px solid var(--accent-strong);
  outline-offset: 3px;
}

.skip-link {
  position: fixed;
  z-index: 10;
  top: 0.5rem;
  left: 0.5rem;
  padding: 0.7rem 1rem;
  border-radius: 0.5rem;
  background: var(--surface);
  color: var(--text);
  transform: translateY(calc(-100% - 1rem));
}

.skip-link:focus {
  transform: none;
}

.shell {
  width: min(1180px, calc(100% - 2rem));
  margin: 0 auto;
  padding: 0.75rem 0 3rem;
}

.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 0.65rem;
  min-height: 3rem;
}

.brand {
  display: inline-flex;
  align-items: center;
  gap: 0.75rem;
  color: var(--text);
  font-weight: 760;
  letter-spacing: -0.02em;
  text-decoration: none;
}

.brand-mark {
  display: grid;
  width: 2rem;
  height: 2rem;
  place-items: center;
  border: 1px solid var(--border-strong);
  border-radius: 0.72rem;
  background: linear-gradient(145deg, var(--surface-raised), var(--accent-soft));
  box-shadow: inset 0 1px rgba(255, 255, 255, 0.08);
  color: var(--accent-strong);
  font-size: 0.72rem;
  font-weight: 850;
  letter-spacing: 0.04em;
}

.hero {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 1.25rem;
  align-items: end;
  padding: clamp(1rem, 2.5vw, 1.8rem) 0 1.25rem;
}

.eyebrow {
  margin: 0 0 0.45rem;
  color: var(--accent-strong);
  font-size: 0.77rem;
  font-weight: 800;
  letter-spacing: 0.12em;
  text-transform: uppercase;
}

.hero h1 {
  max-width: 32ch;
  margin: 0;
  font-size: clamp(1.875rem, 3vw, 2.5rem);
  line-height: 1.15;
  letter-spacing: -0.035em;
}

.hero-copy {
  max-width: 43rem;
  margin: 0.65rem 0 0;
  color: var(--text-muted);
  font-size: 1rem;
}

.hero-actions {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 0.75rem;
}

.button {
  display: inline-flex;
  min-height: 2.8rem;
  align-items: center;
  justify-content: center;
  padding: 0.72rem 1.05rem;
  border: 1px solid var(--border-strong);
  border-radius: 999px;
  background: var(--surface-raised);
  color: var(--text);
  font: inherit;
  font-weight: 750;
  text-decoration: none;
  transition:
    background 120ms ease,
    border-color 120ms ease,
    transform 120ms ease;
}

#diagnostic-live-reload[hidden] {
  display: none;
}

.button:hover {
  border-color: var(--accent-strong);
  background: var(--surface-hover);
  transform: translateY(-1px);
}

.button-primary {
  border-color: transparent;
  background: var(--accent);
  color: var(--primary-text);
}

.button-primary:hover {
  border-color: transparent;
  background: var(--accent-strong);
}

.summary-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 0.8rem;
}

.card {
  border: 1px solid var(--border);
  border-radius: 1.15rem;
  background: linear-gradient(165deg, var(--surface-raised), var(--surface));
  box-shadow: var(--shadow);
}

.summary-card {
  min-height: 7rem;
  padding: 0.85rem;
}

.card-label {
  margin: 0;
  color: var(--text-muted);
  font-size: 0.78rem;
  font-weight: 720;
  letter-spacing: 0.045em;
  text-transform: uppercase;
}

.card-value {
  margin: 0.5rem 0 0;
  font-size: 1.18rem;
  font-weight: 780;
  letter-spacing: -0.025em;
}

.card-meta {
  margin: 0.35rem 0 0;
  color: var(--text-muted);
  font-size: 0.84rem;
}

.section {
  margin-top: 1.7rem;
}

.section-head {
  display: flex;
  align-items: end;
  justify-content: space-between;
  gap: 1rem;
  margin-bottom: 0.9rem;
}

.section h2 {
  margin: 0;
  font-size: clamp(1.45rem, 3vw, 2rem);
  letter-spacing: -0.035em;
}

.section-note {
  margin: 0;
  color: var(--text-muted);
  font-size: 0.88rem;
}

.table-card {
  overflow: hidden;
}

.table-scroll {
  overflow-x: auto;
}

.table-scroll-hint {
  margin: 0;
  padding: 0.5rem 1rem;
  border-bottom: 1px solid var(--border);
  color: var(--text-muted);
  font-size: 0.85rem;
}

.public-table-scroll:focus-visible {
  outline: 3px solid var(--accent-strong);
  outline-offset: -3px;
}

.public-table-scroll table {
  min-width: 42rem;
}

.public-table-scroll th,
.public-table-scroll td {
  white-space: normal;
  overflow-wrap: anywhere;
}

.public-table-scroll th {
  font-size: 0.8rem;
}

table {
  width: 100%;
  border-collapse: collapse;
}

th,
td {
  padding: 0.92rem 1rem;
  border-bottom: 1px solid var(--border);
  text-align: left;
  vertical-align: middle;
  white-space: nowrap;
}

th {
  color: var(--text-muted);
  background: var(--surface-raised);
  font-size: 0.73rem;
  font-weight: 760;
  letter-spacing: 0.055em;
  text-transform: uppercase;
}

tbody tr:last-child td {
  border-bottom: 0;
}

tbody tr:hover td {
  background: var(--surface-hover);
}

code {
  font-family: "SFMono-Regular", Consolas, "Liberation Mono", monospace;
  font-size: 0.9em;
}

.badge {
  display: inline-flex;
  align-items: center;
  gap: 0.38rem;
  min-height: 1.7rem;
  padding: 0.2rem 0.58rem;
  border: 1px solid transparent;
  border-radius: 999px;
  font-size: 0.76rem;
  font-weight: 780;
  line-height: 1;
}

.badge::before {
  width: 0.42rem;
  height: 0.42rem;
  border-radius: 50%;
  background: currentColor;
  content: "";
}

.badge-accent {
  border-color: color-mix(in srgb, var(--accent-strong) 45%, transparent);
  background: var(--accent-soft);
  color: var(--accent-strong);
}

.badge-success {
  border-color: color-mix(in srgb, var(--success) 45%, transparent);
  background: var(--success-soft);
  color: var(--success);
}

.badge-warning {
  border-color: color-mix(in srgb, var(--warning) 45%, transparent);
  background: var(--warning-soft);
  color: var(--warning);
}

.badge-danger {
  border-color: color-mix(in srgb, var(--danger) 45%, transparent);
  background: var(--danger-soft);
  color: var(--danger);
}

.badge-muted {
  border-color: var(--border);
  background: var(--muted-soft);
  color: var(--text-muted);
}

.footer {
  display: flex;
  justify-content: space-between;
  gap: 1rem;
  margin-top: 2.7rem;
  padding-top: 1.1rem;
  border-top: 1px solid var(--border);
  color: var(--text-muted);
  font-size: 0.8rem;
}

.footer p {
  margin: 0;
}

@media (max-width: 900px) {
  .summary-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .hero {
    grid-template-columns: 1fr;
  }

  .hero-actions {
    align-items: flex-start;
  }
}

@media (max-width: 620px) {
  .shell {
    width: min(100% - 1.15rem, 1180px);
  }

  .topbar {
    min-height: 3rem;
  }

  .hero {
    padding-top: 1rem;
  }

  .summary-grid {
    grid-template-columns: 1fr;
  }

  .section-head,
  .footer {
    align-items: flex-start;
    flex-direction: column;
  }

  th,
  td {
    padding: 0.78rem 0.8rem;
  }
}

.theme-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  justify-content: flex-end;
  margin-top: 0.35rem;
}

.theme-picker {
  color: var(--text-muted);
  font-size: 0.85rem;
}

.theme-picker summary {
  min-height: 2.75rem;
  padding: 0.65rem 0.8rem;
  border: 1px solid var(--border-strong);
  border-radius: 0.7rem;
  background: var(--surface);
  color: var(--text);
  cursor: pointer;
}

.theme-picker summary:hover {
  background: var(--surface-hover);
}

.theme-picker summary:focus-visible {
  outline: 3px solid var(--accent-strong);
  outline-offset: 3px;
}

.theme-picker ul {
  margin: 0.5rem 0 0;
  padding: 0.6rem 1rem 0.6rem 1.8rem;
  border: 1px solid var(--border-strong);
  border-radius: 0.7rem;
  background: var(--surface);
  color: var(--text);
}

.theme-picker li {
  padding: 0.2rem 0;
}
"""

_LIGHT_STYLES = """
:root {
  color-scheme: light;
  --bg: #f4f5f7;
  --bg-soft: #e9edf1;
  --surface: #ffffff;
  --surface-raised: #ffffff;
  --surface-hover: #edf0f3;
  --border: #d6dbe2;
  --border-strong: #7a8492;
  --text: #171923;
  --text-muted: #4b5565;
  --accent: #5945cf;
  --accent-strong: #4935b5;
  --accent-soft: #eeebff;
  --success: #12683c;
  --success-soft: #e5f4eb;
  --warning: #80500c;
  --warning-soft: #fff1db;
  --danger: #a52645;
  --danger-soft: #fce9ee;
  --shadow: 0 6px 20px rgba(38, 43, 60, 0.06);
  --muted-soft: #e9edf1;
  --primary-text: #ffffff;
}

body {
  background: var(--bg);
}
"""

_GREEN_STYLES = """
:root {
  --bg: #101613;
  --bg-soft: #131d17;
  --surface: #17221c;
  --surface-raised: #202e26;
  --surface-hover: #2b3b31;
  --text: #f1f8f3;
  --text-muted: #b4c6ba;
  --accent: #1ed760;
  --accent-strong: #54e58e;
  --accent-soft: #193d28;
  --border: #36473c;
  --border-strong: #738c7c;
  --success: #a4e6b2;
  --success-soft: #244431;
  --warning: #f3c078;
  --warning-soft: #40331f;
  --danger: #ff91a4;
  --danger-soft: #442b33;
  --muted-soft: #2c3b32;
  --primary-text: #0d0e13;
}

body {
  background:
    radial-gradient(circle at 12% 0%, rgba(30, 215, 96, 0.13), transparent 34rem),
    var(--bg);
}

"""


def web_ui_styles() -> str:
    """Choose only static CSS; unknown cookies never become style input."""
    theme = _CURRENT_THEME.get()
    if theme == "light":
        return WEB_UI_STYLES + _LIGHT_STYLES
    if theme == "green":
        return WEB_UI_STYLES + _GREEN_STYLES
    if theme == "dark":
        return WEB_UI_STYLES
    return WEB_UI_STYLES + "@media (prefers-color-scheme: light) {" + _LIGHT_STYLES + "}\n"


def status_badge(label: str, *, tone: BadgeTone) -> str:
    """Render an escaped compact status badge."""

    return f'<span class="badge badge-{tone}" role="status">{html.escape(label)}</span>'
