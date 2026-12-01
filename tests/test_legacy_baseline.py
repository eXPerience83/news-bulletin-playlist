"""Historical fixture baseline must match held v11; obsolete CLI is rejected."""

from __future__ import annotations

import hashlib
import socket
from pathlib import Path

import pytest
from _legacy_baseline import legacy_baseline
from _legacy_dataset import legacy_root

from news_bulletin_playlist.cli import main
from news_bulletin_playlist.inspection_fence import startup_gate
from news_bulletin_playlist.upgrade_inspection_report import upgrade_inspection_report
from news_bulletin_playlist.v11_operational_storage import V11OperationalStore


@pytest.fixture(autouse=True)
def reject_external_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def blocked(*_args: object, **_kwargs: object) -> None:
        pytest.fail("Historical comparison attempted provider I/O")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)


@pytest.mark.parametrize("schema", [6, 7, 8, 9, 10])
def test_read_only_original_inventory_equals_held_v11_report(tmp_path: Path, schema: int) -> None:
    root, _preview = legacy_root(tmp_path, schema)
    originals = {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}
    report = legacy_baseline(root)
    assert report["destination_count"] == 4
    assert report["source_count"] >= 13
    assert report["template_count"] >= 7
    assert (
        report["legacy_state_sha256"] == hashlib.sha256(originals["managed-state.json"]).hexdigest()
    )
    assert originals == {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}

    startup_gate(root, requested=True)
    V11OperationalStore(root).initialize_from_legacy()
    held = upgrade_inspection_report(root)
    assert held["gate"] == "held"
    assert held["legacy_comparison"] == "matching"
    assert report["legacy_state_sha256"] == held["historical_origin_sha256"]
    assert report["sources"] == held["sources"]
    assert report["playlists"] == held["playlists"]
    assert report["owner_templates"] == held["owner_templates"]
    assert report["historical_cover_ids"] == [row["id"] for row in held["historical_covers"]]


def test_removed_preflight_cli_does_not_mutate_data(tmp_path: Path) -> None:
    root, _ = legacy_root(tmp_path, 10)
    before = {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}
    with pytest.raises(SystemExit) as exc:
        main(["legacy-preflight", "--data-dir", str(root)])
    assert exc.value.code == 2
    assert before == {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}
