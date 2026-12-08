"""Versioned administrator password verifier and private initial publication."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import stat
import tempfile
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path

from news_bulletin_playlist.file_durability import fsync_directory
from news_bulletin_playlist.private_persistence import ensure_private_created

ADMIN_CREDENTIAL_FILENAME = "admin-credential.json"
_ITERATIONS = 600_000
_MAX_RECORD_BYTES = 4096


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
        verifier = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITERATIONS)
        return cls(username, salt, verifier)

    def matches(self, username: str, password: str) -> bool:
        candidate = hashlib.pbkdf2_hmac("sha256", password.encode(), self.salt, _ITERATIONS)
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


def _decode(raw: bytes) -> AdminCredential:
    value = json.loads(raw)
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
        except OSError, ValueError:
            raise RuntimeError("Administrator credential is invalid or unreadable") from None

    def initialize(self, credential: AdminCredential) -> None:
        """Publish once without replacing an existing file, even under a race."""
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
