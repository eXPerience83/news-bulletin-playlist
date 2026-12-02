"""Deterministic, bounded collection of unchanged portable playlist ZIP v3 files."""

from __future__ import annotations

import hashlib
import io
import re
import stat
import struct
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from zipfile import ZIP_STORED, BadZipFile, ZipFile, ZipInfo

from news_bulletin_playlist.playlist_bundle import PlaylistBundle, inspect_playlist_bundle_v3
from news_bulletin_playlist.portable_playlists import (
    MAX_PLAYLIST_ZIP_BYTES,
    canonical_json,
)

MAX_MEMBERS = 256
MAX_PAYLOAD_BYTES = 64 * 1024 * 1024
MAX_INDEX_BYTES = 256 * 1024
MAX_ARCHIVE_BYTES = MAX_PAYLOAD_BYTES + 2 * MAX_INDEX_BYTES
_INDEX = "manifest.json"
_HASH = "manifest.sha256"


class CollectionError(ValueError):
    """Safe collection validation error."""


@dataclass(frozen=True, slots=True)
class Member:
    portable_id: str
    kind: str
    document: bytes

    @property
    def path(self) -> str:
        return f"playlists/{self.portable_id}.zip"


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_stored_entry(archive: ZipFile, path: str, data: bytes) -> None:
    info = ZipInfo(path, date_time=(1980, 1, 1, 0, 0, 0))
    info.create_system = 3
    info.external_attr = (stat.S_IFREG | 0o600) << 16
    archive.writestr(info, data)


def _members(documents: Iterable[bytes]) -> Iterator[tuple[Member, PlaylistBundle]]:
    seen: set[str] = set()
    total = 0
    for document in documents:
        total += len(document)
        if len(seen) >= MAX_MEMBERS or total > MAX_PAYLOAD_BYTES:
            raise CollectionError("Collection exceeds aggregate limits")
        if not 0 < len(document) <= MAX_PLAYLIST_ZIP_BYTES:
            raise CollectionError("Collection member exceeds size limit")
        try:
            bundle = inspect_playlist_bundle_v3(document)
        except ValueError as exc:
            raise CollectionError("Invalid individual ZIP v3 member") from exc
        identity = str(bundle.playlist["portable_id"])
        kind = str(bundle.playlist["kind"])
        if identity in seen:
            raise CollectionError("Duplicate collection UUID")
        seen.add(identity)
        yield Member(identity, kind, document), bundle


def _encode(members: list[Member]) -> bytes:
    manifest = canonical_json(
        {
            "format": "news-bulletin-playlist.playlist-collection",
            "version": 1,
            "count": len(members),
            "members": [
                {
                    "portable_id": member.portable_id,
                    "kind": member.kind,
                    "path": member.path,
                    "size": len(member.document),
                    "sha256": _digest(member.document),
                }
                for member in members
            ],
        }
    )
    if len(manifest) > MAX_INDEX_BYTES:
        raise CollectionError("Collection manifest exceeds size limit")
    output = io.BytesIO()
    with ZipFile(output, "w", compression=ZIP_STORED, allowZip64=False) as archive:
        write_stored_entry(archive, _INDEX, manifest)
        write_stored_entry(archive, _HASH, (_digest(manifest) + "\n").encode("ascii"))
        for member in members:
            write_stored_entry(archive, member.path, member.document)
    result = output.getvalue()
    if len(result) > MAX_ARCHIVE_BYTES:
        raise CollectionError("Collection archive exceeds size limit")
    return result


def build_collection(documents: Iterable[bytes]) -> bytes:
    """Validate all individual packages before emitting a collection."""
    members = sorted(
        (member for member, _bundle in _members(documents)), key=lambda member: member.portable_id
    )
    return _encode(members)


def check_classic_directory(document: bytes, offset: int, count: int) -> None:
    """Bound exactly the directory zipfile will parse, before invoking it."""
    # CPython reads ZIP64 locators even when allowZip64=False.
    if document[-42:-38] == b"PK\x06\x07":
        raise CollectionError("ZIP64 collection metadata is unsupported")
    end = len(document) - 22
    for _ in range(count):
        if offset + 46 > end or document[offset : offset + 4] != b"PK\x01\x02":
            raise CollectionError("Invalid collection central directory")
        name_length, extra_length, comment_length = struct.unpack_from("<3H", document, offset + 28)
        if not 0 < name_length <= 50 or extra_length or comment_length:
            raise CollectionError("Invalid collection central directory")
        offset += 46 + name_length
    if offset != end:
        raise CollectionError("Invalid collection central directory")


def inspect_collection(document: bytes) -> tuple[Member, ...]:
    """Validate a collection and return its original member descriptors and bytes."""
    return tuple(member for member, _bundle in inspect_collection_bundles(document))


def inspect_collection_bundles(document: bytes) -> tuple[tuple[Member, PlaylistBundle], ...]:
    """Validate bounded members and the exact canonical outer envelope.

    Regenerating the outer archive checks the manifest, digests, paths, local
    headers and central-directory metadata without trusting manifest fields.
    Return each member with its already validated bundle for immediate consumers.
    No files are extracted or installed.
    """
    if not 22 < len(document) <= MAX_ARCHIVE_BYTES:
        raise CollectionError("Collection archive exceeds size limit")
    try:
        eocd = struct.unpack("<4s4H2IH", document[-22:])
        if (
            eocd[:3] != (b"PK\x05\x06", 0, 0)
            or eocd[3] != eocd[4]
            or not 2 <= eocd[3] <= MAX_MEMBERS + 2
            or eocd[7] != 0
            or not 46 * eocd[3] <= eocd[5] <= 96 * eocd[3]
            or eocd[5] + eocd[6] != len(document) - 22
        ):
            raise CollectionError("Invalid collection ZIP envelope")
        check_classic_directory(document, eocd[6], eocd[3])
        with ZipFile(io.BytesIO(document), allowZip64=False) as archive:
            infos = archive.infolist()
            if len(infos) != eocd[3]:
                raise CollectionError("Invalid collection entry count")
            names: set[str] = set()
            total = 0
            payloads: list[bytes] = []
            for info in infos:
                name = info.filename
                if name == _INDEX:
                    limit = MAX_INDEX_BYTES
                elif name == _HASH:
                    limit = 65
                elif re.fullmatch(r"playlists/[0-9a-f-]{36}\.zip", name):
                    limit = MAX_PLAYLIST_ZIP_BYTES
                    total += info.file_size
                else:
                    raise CollectionError("Invalid collection path")
                if (
                    name in names
                    or info.compress_type != ZIP_STORED
                    or info.flag_bits
                    or info.compress_size != info.file_size
                    or not 0 < info.file_size <= limit
                    or total > MAX_PAYLOAD_BYTES
                ):
                    raise CollectionError("Invalid collection ZIP entry")
                names.add(name)
                if name not in {_INDEX, _HASH}:
                    payloads.append(archive.read(info))
        members = sorted(_members(payloads), key=lambda pair: pair[0].portable_id)
        if _encode([member for member, _bundle in members]) != document:
            raise CollectionError("Collection manifest or ZIP envelope is not canonical")
        return tuple(members)
    except CollectionError:
        raise
    except (BadZipFile, OSError, RuntimeError, ValueError, struct.error) as exc:
        raise CollectionError("Invalid collection archive") from exc
