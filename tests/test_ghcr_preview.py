from datetime import UTC, datetime, timedelta

import pytest

from scripts import ghcr_preview as preview

NOW = datetime(2026, 12, 28, tzinfo=UTC)


def digest(n):
    return f"sha256:{n:064x}"


def version(n, tags, age=800):
    return {
        "name": digest(n),
        "id": n,
        "metadata": {"container": {"tags": tags}},
        "created_at": (NOW - timedelta(hours=age)).isoformat(),
    }


def image():
    return {
        "schemaVersion": 2,
        "mediaType": "application/vnd.oci.image.manifest.v1+json",
        "config": {"digest": digest(99)},
        "layers": [],
    }


def test_edges_distinct_and_rollback_closure():
    runs = [
        {
            "head_sha": str(i) * 40,
            "status": "completed",
            "conclusion": "success",
            "created_at": f"2026-12-0{i}T00:00:00Z",
        }
        for i in range(1, 5)
    ]
    rows = [
        version(1, ["sha-" + "1" * 40]),
        version(2, ["sha-" + "2" * 40]),
        version(3, ["sha-" + "3" * 40, "sha-" + "4" * 40, "edge"]),
        version(4, []),
        version(5, ["v0.1.3"]),
        version(6, [], 720),
        version(7, ["candidate-pr-10-abcdef123456"]),
        version(8, ["sha-abcdef0"]),
    ]
    docs = {r["name"]: image() for r in rows}
    docs[digest(2)] = {
        "schemaVersion": 2,
        "mediaType": "application/vnd.oci.image.index.v1+json",
        "manifests": [{"digest": digest(4)}],
    }
    refs = dict.fromkeys(docs, "api-empty")
    prs = {10: {"state": "open", "head": {"sha": "abcdef123456" + "0" * 28}}}
    result = preview.simulate(rows, docs, refs, runs, prs, NOW)
    assert result[digest(1)]["status"] == "REVIEW"
    for n in range(2, 8):
        assert result[digest(n)]["status"] == "PROTECTED"
    assert result[digest(8)]["status"] == "HOLD"
    result = preview.simulate(
        rows, docs, refs, runs, prs, NOW, legacy={"sha-abcdef0": "abcdef0" + "0" * 33}
    )
    assert result[digest(8)]["status"] == "REVIEW"
    refs[digest(1)] = "unverified"
    assert preview.simulate(rows, docs, refs, runs, prs, NOW)[digest(1)]["status"] == "HOLD"


def test_reject_incomplete_graph_and_ambiguous_inventory():
    rows = [version(1, ["stable"])]
    doc = image()
    doc["subject"] = {"digest": digest(2)}
    with pytest.raises(ValueError, match="orphan"):
        preview.simulate(rows, {digest(1): doc}, {digest(1): "api-empty"}, [], {}, NOW)
    with pytest.raises(ValueError, match="Duplicate"):
        preview.inventory(rows + rows)
    with pytest.raises(ValueError, match="Incomplete"):
        preview.simulate(rows, {digest(1): image()}, {}, [], {}, NOW)


def test_open_pr_supersession_and_unknown_revision():
    rows = [
        version(1, ["candidate-pr-10-abcdef123456"], 820),
        version(2, ["candidate-pr-10-abcdef123457"], 790),
        version(3, ["candidate-pr-10-abcdef123458"], 790),
    ]
    docs = {row["name"]: image() for row in rows}
    refs = dict.fromkeys(docs, "api-empty")
    prs = {10: {"state": "open", "head": {"sha": "abcdef123458" + "0" * 28}}}
    result = preview.simulate(rows, docs, refs, [], prs, NOW)
    assert result[digest(1)]["status"] == "REVIEW"
    assert result[digest(2)]["status"] == "HOLD"
    assert result[digest(3)]["status"] == "PROTECTED"
    prs[10]["head"]["sha"] = "unknown"
    result = preview.simulate(rows, docs, refs, [], prs, NOW)
    assert all(row["status"] == "HOLD" for row in result.values())


def test_unresolved_parent_does_not_prove_a_retained_root():
    rows = [version(1, ["unknown"]), version(2, [])]
    docs = {
        digest(1): {
            "schemaVersion": 2,
            "mediaType": "application/vnd.oci.image.index.v1+json",
            "manifests": [{"digest": digest(2)}],
        },
        digest(2): image(),
    }
    refs = dict.fromkeys(docs, "api-empty")
    result = preview.simulate(rows, docs, refs, [], {}, NOW)
    assert result[digest(2)]["status"] == "HOLD"
    assert result[digest(2)]["reasons"] == ["unresolved-parent"]


def test_partial_promotion_and_missing_referrers_are_not_retirement_evidence():
    rows = [version(1, ["sha-" + "1" * 40]), version(2, [])]
    docs = {row["name"]: image() for row in rows}
    refs = {digest(1): "api-empty", digest(2): "api-and-fallback-unavailable"}
    result = preview.simulate(rows, docs, refs, [], {}, NOW, pending={digest(1)})
    assert result[digest(1)]["status"] == result[digest(2)]["status"] == "HOLD"
    assert "partial-promotion" in result[digest(1)]["reasons"]
    assert "referrers-double-404" in result[digest(2)]["reasons"]
    with pytest.raises(ValueError, match="Unknown partial"):
        preview.simulate(rows, docs, refs, [], {}, NOW, pending={digest(3)})


def test_double_404_requires_explicit_pins_and_preserves_their_closure():
    rows = [version(1, []), version(2, []), version(3, []), version(4, [])]
    docs = {row["name"]: image() for row in rows}
    docs[digest(1)] = {
        "schemaVersion": 2,
        "mediaType": "application/vnd.oci.image.index.v1+json",
        "manifests": [{"digest": digest(2)}],
    }
    refs = dict.fromkeys(docs, "api-and-fallback-unavailable")
    refs[digest(4)] = "unverified"
    initial = preview.simulate(rows, docs, refs, [], {}, NOW)
    assert all(row["status"] == "HOLD" for row in initial.values())
    reviewed = preview.simulate(rows, docs, refs, [], {}, NOW, pins={digest(1)})
    assert reviewed[digest(1)]["status"] == reviewed[digest(2)]["status"] == "PROTECTED"
    assert reviewed[digest(3)]["status"] == "REVIEW"
    assert reviewed[digest(4)]["status"] == "HOLD"
    with pytest.raises(ValueError, match="Incomplete graph"):
        preview.simulate(rows, docs, refs, [], {}, NOW, pins={digest(5)})


def test_history_blocks_an_active_writer_and_identifies_an_interruption(monkeypatch):
    run = {
        "status": "completed",
        "conclusion": "failure",
        "head_branch": "main",
        "head_sha": "1" * 40,
        "path": ".github/workflows/publish-beta-amd64.yml",
    }

    def history(url, auth, key):
        return [run] if run["path"].split("/")[-1] in url else []

    monkeypatch.setattr(preview, "pages", history)
    tags = {
        "sha-" + "1" * 40: digest(1),
        "beta-0.3.0b1-" + "1" * 40: digest(2),
        "beta-0.3.0b1-" + "2" * 40: digest(3),
        "v0.1.3": digest(4),
    }
    _, pending = preview.publication_history("fixture", tags)
    assert pending == {digest(2)}
    for channel, expected in (("edge", 1), ("stable", 4)):
        run["path"] = f".github/workflows/publish-{channel}-amd64.yml"
        _, pending = preview.publication_history("fixture", tags)
        assert pending == {digest(expected)}
    run["status"] = "queued"
    with pytest.raises(ValueError, match="still active"):
        preview.publication_history("fixture", tags)
