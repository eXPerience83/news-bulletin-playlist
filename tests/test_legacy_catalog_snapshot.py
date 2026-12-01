"""Pure v6–v10 frozen catalogue codec, no provider or startup I/O."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from _legacy_dataset import legacy_root as _root

from news_bulletin_playlist.legacy_catalog_snapshot import (
    FrozenLegacySnapshotError,
    build_legacy_snapshot,
    parse_legacy_snapshot,
)
from news_bulletin_playlist.legacy_materialization import LegacyProvenance


def _files(root: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}


@pytest.mark.parametrize("schema", [6, 7, 8, 9, 10])
def test_frozen_sidecar_exact_sources_and_templates_without_state_changes(
    tmp_path: Path, schema: int
) -> None:
    root, preview = _root(tmp_path, schema)
    before = _files(root)
    raw = before["managed-state.json"]
    payload = build_legacy_snapshot(preview, raw)
    assert build_legacy_snapshot(preview, raw) == payload
    decoded = parse_legacy_snapshot(payload)
    assert decoded.managed_schema_version == schema
    assert len(decoded.sources) == 13
    assert len(decoded.templates) == 7
    assert all(s.provenance is LegacyProvenance.IMAGE_PRESET for s in decoded.sources)
    assert all(t.provenance is LegacyProvenance.IMAGE_PRESET for t in decoded.templates)
    assert {s.installed.id for s in decoded.sources} == {
        s.installed.id for s in preview.source_snapshots
    }
    assert {s.installed for s in decoded.sources} == {s.installed for s in preview.source_snapshots}
    assert decoded.templates == preview.template_snapshots
    assert b"secret-oauth" not in payload
    assert b"secret-history" not in payload
    assert b"pending-post" not in payload
    assert b"AAAAAAAAAAAAAAAAAAAAAA" not in payload
    assert _files(root) == before


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d.update(schema_version=2),
        lambda d: d.update(managed_schema_version=True),
        lambda d: d.update(managed_state_sha256="A" * 64),
        lambda d: d.update(unexpected="field"),
        lambda d: d.update(sources=[]),
        lambda d: d.update(templates=[{"id": "bad"}]),
    ],
)
def test_corrupt_sidecar_data_is_rejected(tmp_path: Path, change) -> None:
    root, preview = _root(tmp_path)
    data = json.loads(build_legacy_snapshot(preview, (root / "managed-state.json").read_bytes()))
    change(data)
    bad = (json.dumps(data) + "\n").encode("utf-8")
    with pytest.raises(FrozenLegacySnapshotError):
        parse_legacy_snapshot(bad)


def test_duplicate_json_field_is_rejected() -> None:
    with pytest.raises(FrozenLegacySnapshotError):
        parse_legacy_snapshot(b'{"format":"a","format":"b"}')
