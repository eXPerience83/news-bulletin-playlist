"""Versioned administrator password verifier and private initial publication."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import stat
import tempfile
import time
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path

from news_bulletin_playlist.data_root_io import DataRootIOError, _locked_root
from news_bulletin_playlist.file_durability import fsync_directory
from news_bulletin_playlist.private_persistence import ensure_private_created

ADMIN_CREDENTIAL_FILENAME = "admin-credential.json"
RECOVERY_CONFIRMATION = "I-STOPPED-RUNTIME-RESET-ADMIN"
_ITERATIONS = 600_000
_MAX_RECORD_BYTES = 4096


def _derive_verifier(secret: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", secret.encode(), salt, _ITERATIONS)


@dataclass(frozen=True, slots=True)
class AdminBootstrap:
    """Short-lived operator setup capability; never a login password."""

    salt: bytes = field(repr=False)
    verifier: bytes = field(repr=False)
    expires_at: float

    @classmethod
    def from_code(cls, code: str) -> AdminBootstrap:
        if re.fullmatch(r"[0-9a-f]{64}", code) is None:
            raise RuntimeError("Administration setup code must be 64 lowercase hex characters")
        salt = secrets.token_bytes(16)
        verifier = _derive_verifier(code, salt)
        return cls(salt, verifier, time.monotonic() + 1800)

    def matches(self, code: str) -> bool:
        if time.monotonic() >= self.expires_at or re.fullmatch(r"[0-9a-f]{64}", code) is None:
            return False
        return hmac.compare_digest(_derive_verifier(code, self.salt), self.verifier)


@dataclass(frozen=True, slots=True)
class AdminCredential:
    """Version 1 uses PBKDF2-HMAC-SHA256 with a fixed, bounded work factor."""

    username: str
    salt: bytes = field(repr=False)
    verifier: bytes = field(repr=False)

    def __post_init__(self) -> None:
        if (
            not self.username
            or self.username != self.username.strip()
            or len(self.username) > 128
            or ":" in self.username
            or not self.username.isprintable()
            or len(self.salt) != 16
            or len(self.verifier) != 32
        ):
            raise ValueError("Invalid administrator credential record")

    @classmethod
    def create(cls, username: str, password: str) -> AdminCredential:
        if not password.strip() or len(password) < 16 or "\r" in password or "\n" in password:
            raise ValueError("Invalid administrator password")
        salt = secrets.token_bytes(16)
        verifier = _derive_verifier(password, salt)
        return cls(username, salt, verifier)

    def matches(self, username: str, password: str) -> bool:
        candidate = _derive_verifier(password, self.salt)
        password_matches = hmac.compare_digest(candidate, self.verifier)
        username_matches = hmac.compare_digest(username.encode(), self.username.encode())
        return password_matches and username_matches

    def _encode(self) -> bytes:
        return (
            json.dumps(
                {
                    "version": 1,
                    "username": self.username,
                    "salt": self.salt.hex(),
                    "verifier": self.verifier.hex(),
                },
                sort_keys=True,
            )
            + "\n"
        ).encode()


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate administrator credential field")
        result[key] = value
    return result


def _decode(raw: bytes) -> AdminCredential:
    value = json.loads(raw, object_pairs_hook=_unique_fields)
    if (
        not isinstance(value, dict)
        or set(value) != {"version", "username", "salt", "verifier"}
        or type(value["version"]) is not int
        or value["version"] != 1
        or not all(isinstance(value[key], str) for key in ("username", "salt", "verifier"))
        or len(value["salt"]) != 32
        or len(value["verifier"]) != 64
    ):
        raise ValueError("Invalid administrator credential record")
    return AdminCredential(
        value["username"], bytes.fromhex(value["salt"]), bytes.fromhex(value["verifier"])
    )


class AdminCredentialStore:
    """No implicit migration: absence is distinct from an invalid credential."""

    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / ADMIN_CREDENTIAL_FILENAME

    def load(self) -> AdminCredential | None:
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return None
        except OSError:
            raise RuntimeError("Administrator credential cannot be opened") from None
        try:
            with os.fdopen(fd, "rb") as handle:
                metadata = os.fstat(handle.fileno())
                if (
                    not stat.S_ISREG(metadata.st_mode)
                    or metadata.st_uid != os.geteuid()
                    or stat.S_IMODE(metadata.st_mode) & 0o077
                ):
                    raise ValueError("Unsafe credential file")
                raw = handle.read(_MAX_RECORD_BYTES + 1)
                if len(raw) > _MAX_RECORD_BYTES:
                    raise ValueError("Oversized credential file")
                return _decode(raw)
        except OSError, ValueError, RecursionError:
            raise RuntimeError("Administrator credential is invalid or unreadable") from None

    def initialize(self, credential: AdminCredential) -> None:
        """Publish once without replacing an existing file, even under a race."""
        self._publish(credential, replace=False)

    def replace(self, expected: AdminCredential, credential: AdminCredential) -> None:
        """Replace only the durable credential that the caller authenticated."""
        try:
            with _locked_root(self.path.parent):
                if self.load() != expected:
                    raise RuntimeError(
                        "Administrator credential changed; restart and inspect state"
                    )
                self._publish(credential, replace=True)
        except DataRootIOError:
            raise RuntimeError("Administrator credential data root cannot be locked") from None

    def recover(self, credential: AdminCredential, *, confirm: str) -> None:
        """Offline host recovery; the operator must stop all runtime processes first."""
        if confirm != RECOVERY_CONFIRMATION:
            raise RuntimeError("Explicit offline administrator recovery confirmation is required")
        try:
            with _locked_root(self.path.parent):
                metadata = self.path.lstat()
                if (
                    not stat.S_ISREG(metadata.st_mode)
                    or metadata.st_uid != os.geteuid()
                    or stat.S_IMODE(metadata.st_mode) & 0o077
                ):
                    raise RuntimeError("Unsafe administrator credential file; inspect state")
                # A private regular file may contain an invalid record. Recovery
                # intentionally replaces it without decoding its previous contents.
                self._publish(credential, replace=True)
        except FileNotFoundError:
            raise RuntimeError("No stored administrator credential to recover") from None
        except OSError, DataRootIOError:
            raise RuntimeError("Administrator credential recovery failed; inspect state") from None

    def _publish(self, credential: AdminCredential, *, replace: bool) -> None:
        temporary: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=self.path.parent, prefix=".admin-credential-", delete=False
            ) as handle:
                temporary = Path(handle.name)
                ensure_private_created(handle.fileno())
                handle.write(credential._encode())
                handle.flush()
                os.fsync(handle.fileno())
            if replace:
                os.replace(temporary, self.path)
            else:
                os.link(temporary, self.path)
            fsync_directory(self.path.parent)
        except FileExistsError:
            raise RuntimeError("Administrator credential already exists") from None
        except OSError:
            raise RuntimeError(
                "Administrator credential publication failed; inspect state"
            ) from None
        finally:
            if temporary is not None:
                with suppress(OSError):
                    temporary.unlink(missing_ok=True)
