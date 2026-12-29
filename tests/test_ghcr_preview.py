import copy
import hashlib
import io
import json
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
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
    assert result[digest(8)]["reasons"] == ["verified-historical-publication"]
    refs[digest(1)] = "unverified"
    assert preview.simulate(rows, docs, refs, runs, prs, NOW)[digest(1)]["status"] == "HOLD"


def test_one_off_selects_by_channel_only_and_normal_review_keeps_thirty_days():
    rows = [
        version(1, ["sha-" + "1" * 40, "dev"], 2),
        version(2, ["sha-" + "2" * 40]),
        version(3, ["sha-" + "3" * 40, "edge"]),
        version(4, ["v1.0.0"]),
        version(5, ["beta-1.1.0b1-" + "b" * 40]),
        version(6, ["latest"]),
        version(7, []),
    ]
    docs = {row["name"]: image() for row in rows}
    docs[digest(2)] = {
        "schemaVersion": 2,
        "mediaType": "application/vnd.oci.image.index.v1+json",
        "manifests": [{"digest": digest(7)}],
    }
    refs = dict.fromkeys(docs, "api-and-fallback-unavailable")
    runs = [
        dict(
            head_sha=str(i) * 40,
            status="completed",
            conclusion="success",
            created_at=f"2026-12-0{i}T00:00:00Z",
        )
        for i in (1, 2, 3)
    ]
    result = preview.simulate(rows, docs, refs, runs, {}, NOW, one_off=True)
    assert result[digest(1)]["status"] == "REVIEW"
    assert all(result[digest(i)]["status"] == "PROTECTED" for i in range(2, 8))
    assert preview.simulate(rows, docs, refs, runs, {}, NOW)[digest(1)]["status"] == "PROTECTED"
    old = copy.deepcopy(rows)
    old[0]["created_at"] = "2026-01-01T00:00:00Z"
    review = preview.simulate(old, docs, refs, runs, {}, NOW)
    assert review[digest(1)]["status"] == "HOLD"
    assert "referrers-double-404" in review[digest(1)]["reasons"]
    assert all(review[digest(i)]["status"] == "PROTECTED" for i in range(2, 8))
    assert preview.simulate(old, docs, refs, runs, {}, NOW, weekly=True) == review
    with pytest.raises(ValueError, match="ordinary grace period"):
        preview.simulate(rows, docs, refs, runs, {}, NOW, weekly=True, one_off=True)
    with pytest.raises(ValueError, match="two distinct"):
        preview.simulate(rows, docs, refs, runs[:2], {}, NOW, weekly=True)
    repeated = [*runs, dict(runs[-1], created_at="2026-12-04T00:00:00Z")]
    with pytest.raises(ValueError, match="Ambiguous recent Edge deliveries"):
        preview.simulate(rows, docs, refs, repeated, {}, NOW, weekly=True)
    with pytest.raises(ValueError):
        preview.simulate(rows, docs, refs, runs[:2], {}, NOW, one_off=True)
    with pytest.raises(ValueError):
        preview.simulate(rows, docs, refs, runs, {}, NOW, one_off=True, pins=set())
    missing = copy.deepcopy(rows)
    missing[1]["metadata"]["container"]["tags"] = []
    for mode in (False, True):
        with pytest.raises(ValueError, match="Unresolved recent successful Edge"):
            preview.simulate(missing, docs, refs, runs, {}, NOW, one_off=mode)
    wrong_beta = copy.deepcopy(rows)
    wrong_beta[4]["metadata"]["container"]["tags"] = ["v1.0.0-rc1", "beta"]
    with pytest.raises(ValueError, match="Unresolved beta roots"):
        preview.simulate(wrong_beta, docs, refs, runs, {}, NOW, one_off=True)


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


@pytest.mark.parametrize("channel", ["beta", "edge", "stable"])
def test_only_later_success_on_same_reference_can_resolve_interruption(channel):
    revision = "1" * 40
    tag = {"beta": "beta-0.3.0b1-" + revision, "edge": "sha-" + revision, "stable": "v0.1.3"}[
        channel
    ]
    tags = {tag: digest(1)}
    failure = dict(head_sha=revision, conclusion="failure", created_at="2026-12-01T00:00:00Z")
    success = dict(head_sha=revision, conclusion="success", created_at="2026-12-02T00:00:00Z")
    assert preview.interrupted_references({channel: [success, failure]}, tags) == (
        {digest(1)} if channel == "stable" else set()
    )
    for changed in (
        dict(success, head_sha="2" * 40),
        dict(success, created_at=failure["created_at"]),
    ):
        assert preview.interrupted_references({channel: [failure, changed]}, tags) == {digest(1)}


def test_earlier_edge_must_precede_failed_retry_with_no_promotion():
    revision = "1" * 40
    run = dict(head_sha=revision, run_attempt=1, workflow_id=7)
    success = dict(run, id=1, conclusion="success", created_at="2026-12-01T10:00:00Z")
    failed = dict(
        run,
        id=2,
        conclusion="failure",
        created_at="2026-12-01T11:00:00Z",
        run_started_at="2026-12-01T11:00:01Z",
    )
    immutable = "Publish or reuse immutable main SHA tag"
    promote = "Promote exact digest to edge aliases"
    jobs = {
        1: dict(
            success,
            steps={
                immutable: dict(
                    result="success", start="2026-12-01T10:01:00Z", end="2026-12-01T10:02:00Z"
                ),
                promote: dict(result="success", end="2026-12-01T10:03:00Z"),
            },
        ),
        2: dict(failed, steps={immutable: dict(result="failure"), promote: dict(result="skipped")}),
    }
    records = {
        digest(1): dict(created_at="2026-12-01T10:01:30Z", updated_at="2026-12-01T10:01:30Z")
    }
    args = ({"edge": [failed, success]}, {"sha-" + revision: digest(1)})
    assert not preview.interrupted_references(*args, records=records, jobs=jobs)
    missing_job = dict(success, id=3)
    history = {"edge": [failed, missing_job, success]}
    assert not preview.interrupted_references(history, args[1], records=records, jobs=jobs)
    assert preview.interrupted_references(
        {"edge": [failed, missing_job]}, args[1], records=records, jobs=jobs
    ) == {digest(1)}
    jobs[2]["steps"][promote]["result"] = "failure"
    assert preview.interrupted_references(*args, records=records, jobs=jobs) == {digest(1)}
    jobs[2]["steps"][promote]["result"] = "skipped"
    records[digest(1)]["updated_at"] = failed["run_started_at"]
    assert preview.interrupted_references(*args, records=records, jobs=jobs) == {digest(1)}


def test_http_errors_are_bounded_and_do_not_disclose_credentials(monkeypatch, capsys):
    sentinels = ("access-fixture", "refresh-fixture", "auth-fixture", "verifier-fixture")
    payload = " ".join(sentinels).encode()
    url = preview.API + "/test"

    class Response(io.BytesIO):
        headers = {}

    class Opener:
        def open(self, request, timeout):
            assert timeout == 30
            if request.full_url == url:
                raise urllib.error.HTTPError(url, 302, payload.decode(), {}, io.BytesIO(payload))
            return Response(payload + b"x" * (4 * 1024**2))

    def build(handler):
        assert isinstance(handler, preview.NoRedirect)
        assert handler.redirect_request(None, None, 302, "", {}, url) is None
        return Opener()

    monkeypatch.setattr(preview.urllib.request, "build_opener", build)
    for endpoint, match in ((url, "HTTP 302"), (url + "/large", "Response too large")):
        with pytest.raises(ValueError, match=match) as error:
            preview.get(endpoint, sentinels[2])
        output = capsys.readouterr()
        assert all(value not in str(error.value) + output.out + output.err for value in sentinels)
    monkeypatch.setattr(preview, "get", lambda *args: (b'{"total_count":1,"workflow_runs":[]}', ""))
    with pytest.raises(ValueError, match="Incomplete run history"):
        preview.pages(url + "?branch=main", "fixture", "workflow_runs")


def test_preview_rechecks_pr_heads_and_is_repeatable(monkeypatch):
    revision = "a" * 40
    row = version(1, ["candidate-pr-10-abcdef123456"])
    raw = json.dumps(image()).encode()
    row["name"] = "sha256:" + hashlib.sha256(raw).hexdigest()
    rows = [row]
    original = copy.deepcopy(rows)
    env = {
        "GITHUB_REPOSITORY": preview.OWNER + "/" + preview.REPO,
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_ACTOR_ID": "16572400",
        "GITHUB_TRIGGERING_ACTOR": preview.OWNER,
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_SHA": revision,
        "GITHUB_TOKEN": "fixture-token",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(preview, "pages", lambda url, auth, key=None: [] if key else rows)
    pr = {"number": 10, "state": "open", "head": {"sha": "abcdef123456" + "0" * 28}}

    def get(url, auth, *, missing=False):
        if url.endswith("/commits/main"):
            return json.dumps({"sha": revision}).encode(), ""
        if url.endswith("/pulls/10"):
            return json.dumps(pr).encode(), ""
        if url.startswith("https://ghcr.io/token?"):
            return b'{"token":"ephemeral-fixture"}', ""
        if url.endswith(row["name"]) and not missing:
            return raw, ""
        assert missing
        return None, ""

    monkeypatch.setattr(preview, "get", get)
    results = []
    for _ in range(2):
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            preview.main()
        assert "fixture" not in out.getvalue() + err.getvalue()
        results.append(json.loads(out.getvalue().splitlines()[-1])["rows"])
    assert results[0] == results[1] and rows == original
    assert results[0][row["name"]]["status"] == "PROTECTED"
    with monkeypatch.context() as scoped:
        scoped.setenv("GITHUB_EVENT_NAME", "schedule")
        scoped.setenv("CHANNEL_REVIEW", "true")
        with pytest.raises(ValueError, match="Invalid review mode"):
            preview.main()
        scoped.setenv("CHANNEL_REVIEW", "false")
        with pytest.raises(ValueError, match="two distinct"):
            preview.main()
        published = [
            version(1, ["sha-" + "a" * 40, "edge"]),
            version(2, ["sha-" + "b" * 40]),
            version(3, ["v1.0.0"]),
            version(4, ["beta-1.1.0b1-" + "c" * 40]),
        ]
        runs = [
            dict(head_sha=letter * 40, status="completed", conclusion="success", created_at=date)
            for letter, date in (("a", "2026-12-02T00:00:00Z"), ("b", "2026-12-01T00:00:00Z"))
        ]
        manifests = {r["name"]: image() for r in published}
        scoped.setattr(preview, "pages", lambda url, auth, key=None: [] if key else published)
        scoped.setattr(preview, "publication_history", lambda *args: ({"edge": runs}, set()))
        scoped.setattr(preview, "referrer_state", lambda *args: "api-empty")
        scoped.setattr(
            preview,
            "registry_snapshot",
            lambda *args: (manifests, dict.fromkeys(manifests, "api-empty")),
        )
        with redirect_stdout(io.StringIO()) as out:
            preview.main()
        assert out.getvalue().splitlines() == ["30-day read-only review Counter({'PROTECTED': 4})"]
        scoped.setenv("GITHUB_RUN_ATTEMPT", "2")
        with pytest.raises(ValueError, match="first scheduled"):
            preview.main()
    with monkeypatch.context() as scoped:
        scoped.setenv("GITHUB_ACTOR_ID", "0")
        with pytest.raises(ValueError, match="owner dispatch"):
            preview.main()
    monkeypatch.setenv("CHANNEL_REVIEW", "true")
    with pytest.raises(ValueError, match="two distinct"):
        preview.main()
    monkeypatch.delenv("CHANNEL_REVIEW")
    with monkeypatch.context() as scoped:
        states = iter(["api-empty", "unverified"])
        scoped.setattr(preview, "referrer_state", lambda *args: next(states))
        with pytest.raises(ValueError, match="Referrer evidence changed"):
            preview.main()
    with monkeypatch.context() as scoped:
        history = iter([[], [{"id": 42}]])
        scoped.setattr(
            preview,
            "pages",
            lambda url, auth, key=None: (
                next(history) if "container.yml" in url else [] if key else rows
            ),
        )
        with pytest.raises(ValueError, match="Historical publication evidence changed"):
            preview.main()
    reads = iter([pr, dict(pr, state="closed")])
    monkeypatch.setattr(
        preview,
        "get",
        lambda url, auth, **kwargs: (
            (json.dumps(next(reads)).encode(), "")
            if url.endswith("/pulls/10")
            else get(url, auth, **kwargs)
        ),
    )
    with pytest.raises(ValueError, match="PR state changed"):
        preview.main()
