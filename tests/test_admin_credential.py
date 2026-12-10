from __future__ import annotations

import json
from pathlib import Path

import pytest

from news_bulletin_playlist import admin_credential
from news_bulletin_playlist.admin_credential import (
    RECOVERY_CONFIRMATION,
    AdminBootstrap,
    AdminCredential,
    AdminCredentialStore,
)

_PASSWORD = "contraseña segura de prueba"


def test_credential_round_trip_is_private_and_salted(tmp_path: Path) -> None:
    store = AdminCredentialStore(tmp_path)
    assert store.load() is None
    credential = AdminCredential.create("admin", _PASSWORD)
    other = AdminCredential.create("admin", _PASSWORD)
    assert credential.salt != other.salt
    assert credential.verifier != other.verifier
    assert credential.matches("admin", _PASSWORD)
    assert not credential.matches("admin", _PASSWORD + "ñ")
    assert not credential.matches("other", _PASSWORD)
    store.initialize(credential)
    assert store.load() == credential
    assert store.path.stat().st_mode & 0o077 == 0
    assert _PASSWORD not in store.path.read_text()
    assert credential.verifier.hex() not in repr(credential)
    with pytest.raises(RuntimeError, match="already exists"):
        store.initialize(other)
    assert store.load() == credential


@pytest.mark.parametrize("raw", [b"", b"{}", b"null", b"x" * 4097, b'{"version": 2}'])
def test_invalid_credential_never_becomes_absent(tmp_path: Path, raw: bytes) -> None:
    store = AdminCredentialStore(tmp_path)
    store.path.write_bytes(raw)
    store.path.chmod(0o600)
    with pytest.raises(RuntimeError, match="invalid or unreadable"):
        store.load()


def test_unsafe_credential_path_fails_closed(tmp_path: Path) -> None:
    store = AdminCredentialStore(tmp_path)
    target = tmp_path / "other.json"
    target.write_text(json.dumps({}))
    store.path.symlink_to(target)
    with pytest.raises(RuntimeError, match="cannot be opened"):
        store.load()
    store.path.unlink()
    store.path.write_text("{}")
    store.path.chmod(0o644)
    with pytest.raises(RuntimeError, match="invalid or unreadable"):
        store.load()


def test_password_policy_preserves_existing_minimum() -> None:
    with pytest.raises(ValueError, match="Invalid administrator password"):
        AdminCredential.create("admin", "ñ" * 15)
    assert AdminCredential.create("admin", "ñ" * 16).matches("admin", "ñ" * 16)


def test_setup_code_expires_without_becoming_a_password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(admin_credential.time, "monotonic", lambda: 10.0)
    code = "ab" * 32
    bootstrap = AdminBootstrap.from_code(code)
    other = AdminBootstrap.from_code(code)
    assert bootstrap.salt != other.salt
    assert bootstrap.verifier != other.verifier
    assert bootstrap.matches(code)
    assert other.matches(code)
    assert not bootstrap.matches("wrong")
    assert not bootstrap.matches("cd" * 32)
    assert code not in repr(bootstrap)
    assert bootstrap.verifier.hex() not in repr(bootstrap)
    monkeypatch.setattr(admin_credential.time, "monotonic", lambda: 1810.0)
    assert not bootstrap.matches(code)


def test_replace_requires_exact_existing_credential(tmp_path: Path) -> None:
    store = AdminCredentialStore(tmp_path)
    original = AdminCredential.create("admin", _PASSWORD)
    changed = AdminCredential.create("operator", _PASSWORD + "ñ")
    store.initialize(original)
    store.replace(original, changed)
    assert store.load() == changed
    assert store.path.stat().st_mode & 0o077 == 0
    with pytest.raises(RuntimeError, match="changed"):
        store.replace(original, original)
    assert store.load() == changed


def test_offline_recovery_replaces_corrupt_private_record(tmp_path: Path) -> None:
    store = AdminCredentialStore(tmp_path)
    replacement = AdminCredential.create("operator", _PASSWORD)
    with pytest.raises(RuntimeError, match="No stored"):
        store.recover(replacement, confirm=RECOVERY_CONFIRMATION)
    store.path.write_text("invalid json")
    store.path.chmod(0o600)
    with pytest.raises(RuntimeError, match="confirmation"):
        store.recover(replacement, confirm="no")
    assert store.path.read_text() == "invalid json"
    store.recover(replacement, confirm=RECOVERY_CONFIRMATION)
    assert store.load() == replacement
    assert store.path.stat().st_mode & 0o077 == 0


def test_offline_recovery_rejects_unsafe_file(tmp_path: Path) -> None:
    store = AdminCredentialStore(tmp_path)
    replacement = AdminCredential.create("operator", _PASSWORD)
    target = tmp_path / "other.json"
    target.write_text("unchanged")
    store.path.symlink_to(target)
    with pytest.raises(RuntimeError, match="Unsafe"):
        store.recover(replacement, confirm=RECOVERY_CONFIRMATION)
    assert target.read_text() == "unchanged"
    assert store.path.is_symlink()
    store.path.unlink()
    store.path.write_text("unsafe permissions")
    store.path.chmod(0o644)
    with pytest.raises(RuntimeError, match="Unsafe"):
        store.recover(replacement, confirm=RECOVERY_CONFIRMATION)
    assert store.path.read_text() == "unsafe permissions"
