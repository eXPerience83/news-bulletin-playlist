"""Server-rendered administration login page."""

from __future__ import annotations

import html
from typing import Literal

from news_bulletin_playlist.web_locale import current_language, tr
from news_bulletin_playlist.web_ui import render_preferences, web_ui_styles

_LOGIN_STYLES = """
.login-shell {
  width: min(30rem, calc(100% - 1.25rem));
  margin: 0 auto;
  padding: 0.75rem 0 2rem;
}

.login-topbar {
  min-height: 3rem;
}

.login-main {
  padding-top: clamp(0.75rem, 2vw, 1.5rem);
}

.login-card {
  padding: clamp(1rem, 3vw, 1.5rem);
}

.login-card h1 {
  margin: 0;
  font-size: clamp(1.875rem, 3vw, 2.5rem);
  line-height: 1.15;
  letter-spacing: -0.035em;
}

.login-card .hero-copy {
  margin-bottom: 0.8rem;
}

.login-card fieldset {
  border: 0;
  padding: 0;
  margin: 0;
  min-width: 0;
}

.login-card label {
  display: block;
  margin-top: 0.9rem;
  font-size: 0.9rem;
  font-weight: 720;
}

.login-card input[type="text"],
.login-card input[type="password"] {
  width: 100%;
  margin-top: 0.35rem;
  padding: 0.72rem 0.78rem;
  border: 1px solid var(--border-strong);
  border-radius: 0.72rem;
  background: var(--bg-soft);
  color: var(--text);
  font: inherit;
}

.login-actions {
  display: flex;
  align-items: center;
  gap: 0.8rem;
  margin-top: 0.85rem;
  flex-wrap: wrap;
}

.login-error,
.login-warning {
  margin: 1rem 0 0;
  padding: 0.82rem 0.95rem;
  border: 1px solid var(--border);
  border-radius: 0.8rem;
}

.login-error {
  border-color: color-mix(in srgb, var(--danger) 35%, transparent);
  background: var(--danger-soft);
}

.login-warning {
  border-color: color-mix(in srgb, var(--warning) 35%, transparent);
  background: var(--warning-soft);
}
"""


def _inspection_warning(inspection_hold: bool) -> str:
    if not inspection_hold:
        return ""
    title = tr("Operator inspection - NOT production ready")
    message = tr(
        "Spotify reconciliation inspection is active. All administration writes are "
        "blocked until the separately confirmed inspection release and a normal restart."
    )
    return f'<p class="login-warning" role="alert"><strong>{title}</strong> {message}</p>'


def render_admin_login_page(
    *,
    invalid_credentials: bool,
    lan_mode: bool,
    migration_available: bool = False,
    inspection_hold: bool = False,
) -> bytes:
    """Render the small dedicated username/password login surface."""

    error_text = tr("Username or password is incorrect.")
    error = (
        f'<div class="login-error" role="alert">{error_text}</div>' if invalid_credentials else ""
    )
    warning_text = tr(
        "Credentials and session traffic use local HTTP without TLS in this deployment. "
        "Keep port 8788 only on a trusted private network."
    )
    warning = (
        f'<div class="login-warning"><strong>{tr("Trusted LAN mode.")}</strong> '
        f"{warning_text}</div>"
        if lan_mode
        else ""
    )
    instructions = tr("Use the administration credentials configured for this installation.")
    migration_link = (
        f'<a class="button" href="/admin/credentials/setup">{tr("Migrate credentials")}</a>'
        if migration_available and not inspection_hold
        else ""
    )
    document = f"""<!doctype html>
<html lang="{current_language()}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="dark light">
  <title>{tr("Sign in")} · News Bulletin Playlists</title>
  <style>{web_ui_styles()}{_LOGIN_STYLES}</style>
</head>
<body>
  <div class="login-shell">
    <header class="topbar login-topbar">
      <a class="brand" href="/" aria-label="{tr("News Bulletin Playlists status")}">
        <span class="brand-mark" aria-hidden="true">NB</span>
        <span>News Bulletin Playlists</span>
      </a>
      <a class="button" href="/">{tr("Status")}</a>
    </header>
    {render_preferences("login")}
    <main class="login-main">
      <section class="card login-card" aria-labelledby="login-title">
        <p class="eyebrow">{tr("Administration")}</p>
        <h1 id="login-title">{tr("Sign in")}</h1>
        <p class="hero-copy">{instructions}</p>
        {warning}
        {_inspection_warning(inspection_hold)}
        {error}
        <form method="post" action="/admin/login">
          <label for="admin-username">{tr("Username")}</label>
          <input id="admin-username" name="username" type="text" value="admin"
                 autocomplete="username" required>
          <label for="admin-password">{tr("Password")}</label>
          <input id="admin-password" name="password" type="password"
                 autocomplete="current-password" required>
          <div class="login-actions">
            <button class="button button-primary" type="submit">{tr("Sign in")}</button>
            <a class="button" href="/">{tr("Back to Status")}</a>
            {migration_link}
          </div>
        </form>
      </section>
    </main>
  </div>
</body>
</html>
"""
    return document.encode("utf-8")


def render_admin_credential_page(
    *,
    mode: Literal["bootstrap", "migration", "rotation"],
    csrf_token: str,
    lan_mode: bool,
    error: bool = False,
    inspection_hold: bool = False,
) -> bytes:
    title = tr(
        {
            "bootstrap": "Set up administration",
            "migration": "Migrate credentials",
            "rotation": "Change credentials",
        }[mode]
    )
    proof_label = tr("Setup code" if mode == "bootstrap" else "Current administration password")
    instructions = tr(
        {
            "bootstrap": "Enter the temporary code configured by the server operator.",
            "migration": "Confirm the current password to replace the deployment credential.",
            "rotation": "Confirm your current password. All sessions will be signed out.",
        }[mode]
    )
    rotation = mode == "rotation"
    action = "/admin/credentials/change" if rotation else "/admin/credentials/setup"
    view = "credentials-change" if rotation else "credentials"
    back = "/admin/" if rotation else "/admin/login"
    back_label = tr("Administration" if rotation else "Sign in")
    warning_text = tr(
        "Credentials and session traffic use local HTTP without TLS in this deployment. "
        "Keep port 8788 only on a trusted private network."
    )
    warning = (
        f'<p class="login-warning"><strong>{tr("Trusted LAN mode.")}</strong> {warning_text}</p>'
        if lan_mode
        else ""
    )
    error_text = tr("Credential setup failed. Check your entries.")
    message = f'<p class="login-error" role="alert">{error_text}</p>' if error else ""
    document = f"""<!doctype html>
<html lang="{current_language()}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="dark light">
  <title>{title} · News Bulletin Playlists</title>
  <style>{web_ui_styles()}{_LOGIN_STYLES}</style>
</head>
<body>
  <div class="login-shell">
    <header class="topbar login-topbar">
      <a class="brand" href="/">{tr("News Bulletin Playlists status")}</a>
      <a class="button" href="/">{tr("Status")}</a>
    </header>
    {render_preferences(view)}
    <main class="login-main">
      <section class="card login-card">
        <h1>{title}</h1>
        <p>{instructions}</p>
        {warning}
        {_inspection_warning(inspection_hold)}
        {message}
        <form method="post" action="{action}">
          <fieldset{" disabled" if inspection_hold else ""}>
          <input type="hidden" name="csrf_token" value="{html.escape(csrf_token, quote=True)}">
          <label for="proof">{proof_label}</label>
          <input id="proof" name="proof" type="password" autocomplete="off" required>
          <label for="username">{tr("Username")}</label>
          <input id="username" name="username" type="text" autocomplete="username" required>
          <label for="password">{tr("New password (at least 16 characters)")}</label>
          <input id="password" name="password" type="password" autocomplete="new-password" required>
          <label for="confirm-password">{tr("Confirm password")}</label>
          <input id="confirm-password" name="confirm_password" type="password"
                 autocomplete="new-password" required>
          <div class="login-actions">
            <button type="submit" class="button button-primary">{tr("Save credentials")}</button>
          </div>
          </fieldset>
          <a class="button" href="{back}">{back_label}</a>
        </form>
      </section>
    </main>
  </div>
</body>
</html>
"""
    return document.encode()
