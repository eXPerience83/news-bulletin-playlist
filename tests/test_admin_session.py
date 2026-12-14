from __future__ import annotations

import ipaddress
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from http.cookies import SimpleCookie
from pathlib import Path

import pytest
from _http_handler import (
    HandlerCaptureMixin,
    basic_header,
    captured_response,
    initialize_handler_capture,
)

from news_bulletin_playlist.admin_credential import AdminCredential, AdminCredentialStore
from news_bulletin_playlist.admin_session import (
    ADMIN_SESSION_ABSOLUTE_TTL,
    ADMIN_SESSION_COOKIE,
    ADMIN_SESSION_CSRF_TTL,
    ADMIN_SESSION_IDLE_TTL,
    AdminSessionManager,
    admin_session_manager_for,
    expired_session_cookie_header,
    session_cookie_header,
)
from news_bulletin_playlist.lan_admin import (
    LanAdminHandler,
    LanAdminSecurity,
    build_engine_runtime_auth,
)
from news_bulletin_playlist.runtime import AdminSecurity

_PASSWORD = "long-enough-admin-password"
_SECRET = "credential-sentinel-never-render"
_NOW = datetime(2026, 9, 23, 12, 0, tzinfo=UTC)


class _Handler(HandlerCaptureMixin, LanAdminHandler):
    def __init__(
        self,
        *,
        security: AdminSecurity,
        path: str,
        form: dict[str, list[str]] | None = None,
        cookie: str | None = None,
        client_ip: str = "127.0.0.1",
    ) -> None:
        self.admin_security = security
        self.spotify_auth = None
        initialize_handler_capture(self, path=path, form=form, password=None, client_ip=client_ip)
        if cookie is not None:
            self.headers["Cookie"] = cookie


class _SharedRouteHandler(_Handler):
    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        if self.path in {"/admin/sources", "/admin/diagnostics"}:
            if self._require_admin() is None:
                return
            self._reply(HTTPStatus.OK, self.path.encode(), content_type="text/plain; charset=utf-8")
            return
        super().do_GET()


def _cookie_for(session_id: str) -> str:
    return f"{ADMIN_SESSION_COOKIE}={session_id}"


def _session_id_from_set_cookie(value: str) -> str:
    cookie = SimpleCookie()
    cookie.load(value)
    return cookie[ADMIN_SESSION_COOKIE].value


def test_session_manager_enforces_idle_and_absolute_expiry() -> None:
    manager = AdminSessionManager()

    idle_session = manager.create_session(now=_NOW)
    idle_cookie = _cookie_for(idle_session)
    assert (
        manager.resolve_session(
            idle_cookie,
            now=_NOW + ADMIN_SESSION_IDLE_TTL - timedelta(seconds=1),
        )
        == idle_session
    )
    assert (
        manager.resolve_session(
            idle_cookie,
            now=_NOW + (ADMIN_SESSION_IDLE_TTL * 2),
        )
        is None
    )

    absolute_session = manager.create_session(now=_NOW)
    absolute_cookie = _cookie_for(absolute_session)
    elapsed = timedelta(minutes=20)
    while elapsed < ADMIN_SESSION_ABSOLUTE_TTL:
        assert manager.resolve_session(absolute_cookie, now=_NOW + elapsed) == absolute_session
        elapsed += timedelta(minutes=20)
    assert (
        manager.resolve_session(
            absolute_cookie,
            now=_NOW + ADMIN_SESSION_ABSOLUTE_TTL,
        )
        is None
    )


def test_background_session_resolution_does_not_extend_idle_expiry() -> None:
    manager = AdminSessionManager()
    session = manager.create_session(now=_NOW)
    cookie = _cookie_for(session)
    for minutes in (10, 20, 29):
        assert (
            manager.resolve_session(cookie, now=_NOW + timedelta(minutes=minutes), touch=False)
            == session
        )
    assert manager.resolve_session(cookie, now=_NOW + ADMIN_SESSION_IDLE_TTL, touch=False) is None


def test_csrf_is_scoped_to_one_session_and_one_use() -> None:
    manager = AdminSessionManager()
    first = manager.create_session(now=_NOW)
    second = manager.create_session(now=_NOW)

    first_token = manager.issue_csrf_token(first, now=_NOW)
    second_token = manager.issue_csrf_token(second, now=_NOW)

    assert first_token != second_token
    assert not manager.consume_csrf_token(second, first_token, now=_NOW)
    assert manager.consume_csrf_token(first, first_token, now=_NOW)
    assert not manager.consume_csrf_token(first, first_token, now=_NOW)


def test_diagnostic_clear_token_is_fresh_and_independent_of_other_forms() -> None:
    manager = AdminSessionManager()
    session = manager.create_session(now=_NOW)
    other = manager.create_session(now=_NOW)
    normal = manager.issue_csrf_token(session, now=_NOW)
    first = manager.issue_csrf_token(session, now=_NOW, diagnostic_clear=True)
    clear = manager.issue_csrf_token(session, now=_NOW, diagnostic_clear=True)

    assert len({normal, first, clear}) == 3
    assert manager.issue_csrf_token(session, now=_NOW) == normal
    assert not manager.consume_csrf_token(session, first, now=_NOW, diagnostic_clear=True)
    assert not manager.consume_csrf_token(other, clear, now=_NOW, diagnostic_clear=True)
    assert not manager.consume_csrf_token(session, clear, now=_NOW)
    assert not manager.consume_csrf_token(session, normal, now=_NOW, diagnostic_clear=True)
    assert manager.consume_csrf_token(session, normal, now=_NOW)
    assert manager.consume_csrf_token(session, clear, now=_NOW, diagnostic_clear=True)
    assert not manager.consume_csrf_token(session, clear, now=_NOW, diagnostic_clear=True)

    expired = manager.issue_csrf_token(session, now=_NOW, diagnostic_clear=True)
    assert not manager.consume_csrf_token(
        session, expired, now=_NOW + ADMIN_SESSION_CSRF_TTL, diagnostic_clear=True
    )


def test_failed_login_tracking_is_bounded_and_discards_inactive_clients() -> None:
    manager = AdminSessionManager()

    for _ in range(100):
        delay = manager.invalid_login_delay("client-a", now=_NOW)
    assert delay == 0.5
    assert manager._login_failures["client-a"] == (_NOW, 7)

    assert manager.invalid_login_delay("client-b", now=_NOW + timedelta(minutes=2)) == 0
    assert "client-a" not in manager._login_failures


def test_session_cookie_attributes_follow_transport() -> None:
    http_cookie = session_cookie_header("opaque-session", secure=False)
    https_cookie = session_cookie_header("opaque-session", secure=True)
    expired_cookie = expired_session_cookie_header(secure=True)

    assert "HttpOnly" in http_cookie
    assert "SameSite=Lax" in http_cookie
    assert "Path=/admin" in http_cookie
    assert "Max-Age=" in http_cookie
    assert "Secure" not in http_cookie

    assert "HttpOnly" in https_cookie
    assert "SameSite=Lax" in https_cookie
    assert "Secure" in https_cookie

    assert "Max-Age=0" in expired_cookie
    assert "Secure" in expired_cookie


def test_anonymous_and_basic_auth_requests_use_first_party_login_boundary() -> None:
    security = LanAdminSecurity(_PASSWORD)

    anonymous = _Handler(security=security, path="/admin/")
    anonymous.do_GET()
    anonymous_response = captured_response(anonymous)
    assert anonymous_response.status == HTTPStatus.SEE_OTHER
    assert anonymous_response.extra_headers["Location"] == "/admin/login"
    assert "WWW-Authenticate" not in anonymous_response.extra_headers

    basic = _Handler(security=security, path="/admin/")
    basic.headers["Authorization"] = basic_header(_PASSWORD)
    basic.do_GET()
    basic_response = captured_response(basic)
    assert basic_response.status == HTTPStatus.SEE_OTHER
    assert basic_response.extra_headers["Location"] == "/admin/login"
    assert "WWW-Authenticate" not in basic_response.extra_headers


def test_login_page_and_generic_invalid_credentials_do_not_echo_secrets() -> None:
    security = LanAdminSecurity(_PASSWORD)

    page = _Handler(security=security, path="/admin/login")
    page.do_GET()
    page_response = captured_response(page)
    page_body = page_response.payload.decode()
    assert page_response.status == HTTPStatus.OK
    assert 'method="post" action="/admin/login"' in page_body
    assert 'name="username"' in page_body
    assert 'name="password"' in page_body
    assert "WWW-Authenticate" not in page_response.extra_headers

    invalid = _Handler(
        security=security,
        path="/admin/login",
        form={"username": ["not-admin"], "password": [_SECRET]},
    )
    invalid.do_POST()
    invalid_response = captured_response(invalid)
    invalid_body = invalid_response.payload.decode()
    assert invalid_response.status == HTTPStatus.UNAUTHORIZED
    assert "Username or password is incorrect." in invalid_body
    assert _SECRET not in invalid_body
    assert "not-admin" not in invalid_body
    assert "WWW-Authenticate" not in invalid_response.extra_headers


def test_successful_login_prevents_fixation_and_session_is_shared_across_admin_routes() -> None:
    security = LanAdminSecurity(_PASSWORD)
    manager = admin_session_manager_for(security)
    attacker_session = manager.create_session()
    attacker_cookie = _cookie_for(attacker_session)

    login = _Handler(
        security=security,
        path="/admin/login",
        form={"username": ["admin"], "password": [_PASSWORD]},
        cookie=attacker_cookie,
    )
    login.do_POST()
    login_response = captured_response(login)
    assert login_response.status == HTTPStatus.SEE_OTHER
    assert login_response.extra_headers["Location"] == "/admin/"

    set_cookie = login_response.extra_headers["Set-Cookie"]
    session_id = _session_id_from_set_cookie(set_cookie)
    assert session_id != attacker_session
    assert manager.resolve_session(attacker_cookie) is None

    cookie = _cookie_for(session_id)
    for path in ("/admin/", "/admin/sources", "/admin/diagnostics"):
        handler = _SharedRouteHandler(security=security, path=path, cookie=cookie)
        handler.do_GET()
        assert captured_response(handler).status == HTTPStatus.OK


def test_lan_login_accepts_unicode_password_and_rejects_mismatch() -> None:
    password = "contraseña-larga-ñ-123"
    security = LanAdminSecurity(password)
    invalid = _Handler(
        security=security,
        path="/admin/login",
        form={"username": ["admin"], "password": [password + "ñ"]},
    )
    invalid.do_POST()
    rejected = captured_response(invalid)
    assert rejected.status == HTTPStatus.UNAUTHORIZED
    assert "Set-Cookie" not in rejected.extra_headers
    assert password not in rejected.payload.decode()

    valid = _Handler(
        security=security,
        path="/admin/login",
        form={"username": ["admin"], "password": [password]},
    )
    valid.do_POST()
    accepted = captured_response(valid)
    assert accepted.status == HTTPStatus.SEE_OTHER
    assert accepted.extra_headers["Location"] == "/admin/"
    session_id = _session_id_from_set_cookie(accepted.extra_headers["Set-Cookie"])
    manager = admin_session_manager_for(security)
    assert manager.resolve_session(_cookie_for(session_id)) == session_id


def test_lan_login_sets_http_session_cookie_attributes() -> None:
    login = _Handler(
        security=LanAdminSecurity(_PASSWORD),
        path="/admin/login",
        form={"username": ["admin"], "password": [_PASSWORD]},
    )

    login.do_POST()
    response = captured_response(login)

    assert response.status == HTTPStatus.SEE_OTHER
    assert response.extra_headers["Location"] == "/admin/"
    cookie = response.extra_headers["Set-Cookie"]
    assert _session_id_from_set_cookie(cookie)
    assert "HttpOnly" in cookie
    assert "SameSite=Lax" in cookie
    assert "Path=/admin" in cookie
    assert "Max-Age=" in cookie
    assert "Secure" not in cookie


def test_trusted_https_proxy_login_sets_secure_session_cookie() -> None:
    proxy_ip = "192.0.2.10"
    security = AdminSecurity(
        _PASSWORD,
        trusted_proxy_networks=(ipaddress.ip_network("192.0.2.0/24"),),
        allow_direct_loopback=False,
    )
    login = _Handler(
        security=security,
        path="/admin/login",
        form={"username": ["admin"], "password": [_PASSWORD]},
        client_ip=proxy_ip,
    )
    login.headers["X-Forwarded-Proto"] = "https"

    login.do_POST()
    response = captured_response(login)

    assert response.status == HTTPStatus.SEE_OTHER
    assert response.extra_headers["Location"] == "/admin/"
    cookie = response.extra_headers["Set-Cookie"]
    assert _session_id_from_set_cookie(cookie)
    assert "HttpOnly" in cookie
    assert "SameSite=Lax" in cookie
    assert "Path=/admin" in cookie
    assert "Max-Age=" in cookie
    assert "Secure" in cookie

    untrusted = _Handler(
        security=security,
        path="/admin/login",
        form={"username": ["admin"], "password": [_PASSWORD]},
        client_ip="192.0.3.10",
    )
    untrusted.headers["X-Forwarded-Proto"] = "https"
    untrusted.do_POST()
    rejected = captured_response(untrusted)
    assert rejected.status == HTTPStatus.FORBIDDEN
    assert "Set-Cookie" not in rejected.extra_headers


def test_legacy_csrf_token_cannot_authorize_session_logout() -> None:
    security = LanAdminSecurity(_PASSWORD)
    manager = admin_session_manager_for(security)
    session_id = manager.create_session()
    legacy_token = security.issue_csrf_token()
    logout = _Handler(
        security=security,
        path="/admin/logout",
        form={"csrf_token": [legacy_token]},
        cookie=_cookie_for(session_id),
    )

    logout.do_POST()
    response = captured_response(logout)

    assert response.status == HTTPStatus.FORBIDDEN
    assert manager.resolve_session(_cookie_for(session_id)) == session_id
    assert "Set-Cookie" not in response.extra_headers


def test_logout_requires_csrf_invalidates_session_and_expires_cookie() -> None:
    security = LanAdminSecurity(_PASSWORD)
    manager = admin_session_manager_for(security)
    observed_at = datetime.now(UTC)
    session_id = manager.create_session(now=observed_at)
    cookie = _cookie_for(session_id)
    csrf_token = manager.issue_csrf_token(session_id, now=observed_at)

    logout = _Handler(
        security=security,
        path="/admin/logout",
        form={"csrf_token": [csrf_token]},
        cookie=cookie,
    )
    logout.do_POST()
    response = captured_response(logout)

    assert response.status == HTTPStatus.SEE_OTHER
    assert response.extra_headers["Location"] == "/admin/login"
    assert "Max-Age=0" in response.extra_headers["Set-Cookie"]
    assert manager.resolve_session(cookie) is None

    after_logout = _Handler(security=security, path="/admin/", cookie=cookie)
    after_logout.do_GET()
    assert captured_response(after_logout).status == HTTPStatus.SEE_OTHER


def test_replacing_credential_security_object_invalidates_existing_sessions() -> None:
    previous_security = LanAdminSecurity(_PASSWORD)
    previous_manager = admin_session_manager_for(previous_security)
    session_id = previous_manager.create_session(now=_NOW)
    cookie = _cookie_for(session_id)

    rotated_security = LanAdminSecurity("different-long-enough-password")
    rotated_manager = admin_session_manager_for(rotated_security)

    assert rotated_manager.resolve_session(cookie, now=_NOW) is None


_SETUP_PATH = "/admin/credentials/setup"
_SETUP_CODE = "ab" * 32
_NEW_PASSWORD = "contraseña segura de prueba"


def _setup_form(security: AdminSecurity, proof: str) -> dict[str, list[str]]:
    return {
        "csrf_token": [security.issue_csrf_token()],
        "proof": [proof],
        "username": ["operador"],
        "password": [_NEW_PASSWORD],
        "confirm_password": [_NEW_PASSWORD],
    }


@pytest.mark.parametrize("bootstrap", [False, True])
def test_explicit_credential_setup_and_migration(tmp_path: Path, bootstrap: bool) -> None:
    env = {"NEWS_PLAYLIST_ADMIN_MODE": "lan", "SPOTIFY_CLIENT_ID": "client-id"}
    proof = _SETUP_CODE if bootstrap else _PASSWORD
    key = "NEWS_PLAYLIST_ADMIN_SETUP_CODE" if bootstrap else "NEWS_PLAYLIST_ADMIN_PASSWORD"
    security, _ = build_engine_runtime_auth(tmp_path, environ={**env, key: proof})
    assert isinstance(security, LanAdminSecurity)
    store = AdminCredentialStore(tmp_path)
    assert store.load() is None

    page = _Handler(security=security, path=_SETUP_PATH)
    page.do_GET()
    response = captured_response(page)
    assert response.status == HTTPStatus.OK
    assert proof not in response.payload.decode()
    assert _NEW_PASSWORD not in response.payload.decode()

    login = _Handler(
        security=security,
        path="/admin/login",
        form={"username": ["admin"], "password": [proof]},
    )
    login.do_POST()
    response = captured_response(login)
    if bootstrap:
        assert response.status == HTTPStatus.UNAUTHORIZED
        old_cookie = None
    else:
        assert response.status == HTTPStatus.SEE_OTHER
        session_id = _session_id_from_set_cookie(response.extra_headers["Set-Cookie"])
        old_cookie = _cookie_for(session_id)

    invalid = _Handler(security=security, path=_SETUP_PATH, form=_setup_form(security, "wrong"))
    invalid.do_POST()
    assert captured_response(invalid).status == HTTPStatus.UNAUTHORIZED
    assert store.load() is None

    form = _setup_form(security, proof)
    denied_form = {**form, "csrf_token": ["wrong"]}
    denied = _Handler(security=security, path=_SETUP_PATH, form=denied_form)
    denied.do_POST()
    assert captured_response(denied).status == HTTPStatus.FORBIDDEN
    assert store.load() is None

    setup = _Handler(security=security, path=_SETUP_PATH, form=form)
    setup.do_POST()
    assert captured_response(setup).status == HTTPStatus.SEE_OTHER
    saved = store.load()
    assert saved is not None
    assert saved.matches("operador", _NEW_PASSWORD)
    assert not security.is_authorized(basic_header(proof))
    assert admin_session_manager_for(security).resolve_session(old_cookie) is None

    for settings in (env, {**env, key: proof}):
        restarted, _ = build_engine_runtime_auth(tmp_path, environ=settings)
        assert restarted is not None
        login = _Handler(
            security=restarted,
            path="/admin/login",
            form={"username": ["operador"], "password": [_NEW_PASSWORD]},
        )
        login.do_POST()
        assert captured_response(login).status == HTTPStatus.SEE_OTHER
        replay = _Handler(security=restarted, path=_SETUP_PATH, form=form)
        replay.do_POST()
        assert captured_response(replay).status == HTTPStatus.NOT_FOUND
        replay.do_GET()
        assert captured_response(replay).status == HTTPStatus.NOT_FOUND
    assert store.load() == saved


def test_setup_code_cannot_enable_login_or_extend_transport(tmp_path: Path) -> None:
    env = {
        "NEWS_PLAYLIST_ADMIN_MODE": "lan",
        "SPOTIFY_CLIENT_ID": "client-id",
        "NEWS_PLAYLIST_ADMIN_SETUP_CODE": _SETUP_CODE,
    }
    security, _ = build_engine_runtime_auth(tmp_path, environ=env)
    assert security is not None
    remote = _Handler(security=security, path=_SETUP_PATH, client_ip="8.8.8.8")
    remote.do_GET()
    assert captured_response(remote).status == HTTPStatus.FORBIDDEN
    with pytest.raises(RuntimeError, match="either"):
        build_engine_runtime_auth(
            tmp_path, environ={**env, "NEWS_PLAYLIST_ADMIN_PASSWORD": _PASSWORD}
        )
    with pytest.raises(RuntimeError, match="64 lowercase"):
        build_engine_runtime_auth(
            tmp_path, environ={**env, "NEWS_PLAYLIST_ADMIN_SETUP_CODE": "short"}
        )


def test_uncertain_credential_publication_disables_legacy_sessions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = AdminCredentialStore(tmp_path)
    security = LanAdminSecurity(_PASSWORD, credential_store=store)
    manager = admin_session_manager_for(security)
    cookie = _cookie_for(manager.create_session())
    original_initialize = AdminCredentialStore.initialize

    def publish_then_fail(self: AdminCredentialStore, credential: object) -> None:
        # Simulate the uncertain outcome of a directory fsync failure after publication.
        assert isinstance(credential, AdminCredential)
        original_initialize(self, credential)
        raise RuntimeError("publication outcome uncertain")

    monkeypatch.setattr(AdminCredentialStore, "initialize", publish_then_fail)
    setup = _Handler(security=security, path=_SETUP_PATH, form=_setup_form(security, _PASSWORD))
    setup.do_POST()
    assert captured_response(setup).status == HTTPStatus.SERVICE_UNAVAILABLE
    assert not security.login_available
    assert security.setup_mode is None
    assert manager.resolve_session(cookie) is None
    assert not security.is_authorized(basic_header(_PASSWORD))
    assert store.load() is not None


def test_authenticated_rotation_requires_session_and_current_password(tmp_path: Path) -> None:
    store = AdminCredentialStore(tmp_path)
    original = AdminCredential.create("admin", _PASSWORD)
    store.initialize(original)
    env = {"NEWS_PLAYLIST_ADMIN_MODE": "lan", "SPOTIFY_CLIENT_ID": "client-id"}
    security, _ = build_engine_runtime_auth(tmp_path, environ=env)
    assert isinstance(security, LanAdminSecurity)
    manager = admin_session_manager_for(security)
    path = "/admin/credentials/change"
    anonymous = _Handler(security=security, path=path, form=_setup_form(security, _PASSWORD))
    anonymous.do_POST()
    assert captured_response(anonymous).status == HTTPStatus.SEE_OTHER
    assert store.load() == original

    first = manager.create_session()
    second = manager.create_session()
    cookie = _cookie_for(first)
    page = _Handler(security=security, path=path, cookie=cookie)
    page.do_GET()
    assert captured_response(page).status == HTTPStatus.OK
    assert _PASSWORD not in captured_response(page).payload.decode()

    form = _setup_form(security, "wrong")
    form["csrf_token"] = [manager.issue_csrf_token(first)]
    invalid = _Handler(security=security, path=path, cookie=cookie, form=form)
    invalid.do_POST()
    assert captured_response(invalid).status == HTTPStatus.UNAUTHORIZED
    assert store.load() == original

    form["proof"] = [_PASSWORD]
    form["csrf_token"] = ["invalid"]
    denied = _Handler(security=security, path=path, cookie=cookie, form=form)
    denied.do_POST()
    assert captured_response(denied).status == HTTPStatus.FORBIDDEN
    assert store.load() == original

    form["csrf_token"] = [manager.issue_csrf_token(first)]
    valid = _Handler(security=security, path=path, cookie=cookie, form=form)
    valid.do_POST()
    assert captured_response(valid).status == HTTPStatus.SEE_OTHER
    assert manager.resolve_session(cookie) is None
    assert manager.resolve_session(_cookie_for(second)) is None
    assert not security.is_authorized(basic_header(_PASSWORD))
    saved = store.load()
    assert saved is not None
    assert saved.matches("operador", _NEW_PASSWORD)
    restarted, _ = build_engine_runtime_auth(tmp_path, environ=env)
    assert restarted is not None
    login = _Handler(
        security=restarted,
        path="/admin/login",
        form={"username": ["operador"], "password": [_NEW_PASSWORD]},
    )
    login.do_POST()
    assert captured_response(login).status == HTTPStatus.SEE_OTHER
