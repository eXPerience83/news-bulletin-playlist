from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
EDGE_PATH = ROOT / ".github/workflows/publish-edge-amd64.yml"
STABLE_PATH = ROOT / ".github/workflows/publish-stable-amd64.yml"


def _workflow(path: Path) -> dict[object, object]:
    payload = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    assert isinstance(payload, dict), f"{path.name} must parse to a mapping"
    return payload


def _mapping(value: object, label: str) -> dict[object, object]:
    assert isinstance(value, dict), f"{label} must be a mapping"
    return value


def _publish_job(workflow: dict[object, object]) -> dict[object, object]:
    jobs = _mapping(workflow.get("jobs"), "jobs")
    return _mapping(jobs.get("publish"), "publish job")


def _steps(job: dict[object, object]) -> list[dict[object, object]]:
    raw_steps = job.get("steps")
    assert isinstance(raw_steps, list), "publish steps must be a list"
    assert all(isinstance(step, dict) for step in raw_steps)
    return raw_steps


def _checkout(job: dict[object, object]) -> dict[object, object]:
    matches = [
        step
        for step in _steps(job)
        if isinstance(step.get("uses"), str) and str(step["uses"]).startswith("actions/checkout@")
    ]
    assert len(matches) == 1, "publish job must contain exactly one checkout step"
    return matches[0]


def _script_containing(job: dict[object, object], token: str) -> str:
    runs = [step.get("run") for step in _steps(job)]
    matches = [run for run in runs if isinstance(run, str) and token in run]
    assert len(matches) == 1, f"expected exactly one publish script containing {token!r}"
    return matches[0]


def _assert_contains(script: str, *tokens: str) -> None:
    for token in tokens:
        assert token in script, f"missing release-workflow contract token: {token!r}"


def test_scheduled_ghcr_review_has_only_read_permissions() -> None:
    workflow = _workflow(EDGE_PATH.with_name("ghcr-preview.yml"))
    assert set(_mapping(workflow["on"], "trigger")) == {"schedule", "workflow_dispatch"}
    assert workflow["permissions"] == {}
    jobs = _mapping(workflow["jobs"], "jobs")
    assert set(jobs) == {"preview"}
    preview = _mapping(jobs["preview"], "preview")
    assert preview["permissions"] == {
        "contents": "read",
        "actions": "read",
        "pull-requests": "read",
        "packages": "read",
    }


@pytest.mark.parametrize("channel", ["edge", "beta", "stable"])
def test_publication_requires_fresh_owner_and_exact_scan(channel: str) -> None:
    workflow = _workflow(EDGE_PATH.with_name(f"publish-{channel}-amd64.yml"))
    assert set(_mapping(workflow["on"], "trigger")) == {"workflow_dispatch"}
    steps = _steps(_publish_job(workflow))
    guard = steps[0]
    assert guard["name"] == "Require fresh owner dispatch from main"
    assert "if" not in guard
    env = {
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_ACTOR_ID": "16572400",
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_REPOSITORY": "eXPerience83/news-bulletin-playlist",
    }
    script = str(guard["run"])
    subprocess.run(["bash", "-c", script], env=env, check=True)
    for key in env:
        result = subprocess.run(
            ["bash", "-c", script], env={**env, key: "2"}, capture_output=True, check=False
        )
        assert result.returncode != 0, key

    names = [step.get("name") for step in steps]
    gate = names.index("Enforce critical image vulnerability policy before registry login")
    assert (
        names.index("Collect exact publication scan evidence")
        < names.index("Upload publication vulnerability evidence")
        < gate
        < names.index("Log in to GHCR")
    )
    audit = str(steps[gate]["run"])
    assert steps[gate]["env"]["CRITICAL_REVIEW_ISSUE"] == "${{ inputs.critical_review_issue }}"
    _assert_contains(
        audit,
        "publication-vulnerabilities.json",
        "enforce",
        ' "$(cat "$RUNNER_TEMP/publication-image-id.txt")"',
    )
    publish = _script_containing(_publish_job(workflow), "local_id=")
    _assert_contains(publish, "publication-image-id.txt", "docker image inspect", '= "$local_id"')
    _assert_contains(publish, ' "$local_id" --recheck')
    assert (
        publish.index("imagetools inspect")
        < publish.index("--recheck")
        < publish.index("docker push")
    )


def test_published_scan_reconciliation_requires_current_channel_evidence(tmp_path: Path):
    jobs = _mapping(_workflow(EDGE_PATH.with_name("rescan-published-image.yml"))["jobs"], "jobs")
    job = _mapping(jobs["reconcile-alert"], "reconciliation")
    condition = str(job["if"])
    # Pin the complete writer guard, including the comparison and its grouping.
    assert " ".join(condition.split()) == (
        "${{ github.ref == 'refs/heads/main' && "
        "(github.event_name == 'schedule' || github.event_name == 'workflow_dispatch') && "
        "!cancelled() && (needs.published-image-audit.result == 'success' || "
        "needs.published-image-audit.result == 'failure') }}"
    )
    script = _script_containing(job, "published-scan-complete.txt")
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    receipt = evidence / "published-scan-complete.txt"
    version = evidence / "published-trivy-version.json"
    env = {"GITHUB_RUN_ID": "42", "GITHUB_RUN_ATTEMPT": "2", "CHANNEL": "stable"}
    check = script.split("export SCAN_ATTEMPT=")[0]
    version.write_text(
        json.dumps(
            {
                "Version": "1",
                "VulnerabilityDB": {
                    "Version": 2,
                    "UpdatedAt": "a",
                    "DownloadedAt": "b",
                    "NextUpdate": "c",
                },
            }
        )
    )
    for token in ("42:1:stable", "42:2:edge", "43:2:stable"):
        receipt.write_text(token)
        result = subprocess.run(["bash", "-c", check], cwd=tmp_path, env=env, check=False)
        assert result.returncode != 0
    receipt.write_text("42:2:stable")
    subprocess.run(["bash", "-c", check], cwd=tmp_path, env=env, check=True)
    version.write_text("{}")
    result = subprocess.run(["bash", "-c", check], cwd=tmp_path, env=env, check=False)
    assert result.returncode != 0


def test_expiring_image_admission():
    import os
    import tempfile
    from datetime import datetime, timedelta
    from unittest.mock import patch

    from scripts import critical_admission as gate

    repo = "eXPerience83/fixture"
    source = "a" * 40
    workflow = f"{repo}/.github/workflows/publish.yml@refs/heads/main"
    images = {"candidate": ["sha256:" + "b" * 64, "c" * 64]}
    scope = {
        "repository": repo,
        "workflow": workflow,
        "policy": source,
        "source": source,
        "run": "123",
        "attempt": 1,
        "issue": "9",
        "images": images,
    }
    now = datetime.now(UTC).replace(microsecond=0)
    expiry = (now + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    digest = gate.fingerprint(scope)
    comment = {
        "id": 42,
        "user": {"id": gate.OWNER_ID, "login": gate.OWNER, "type": "User"},
        "author_association": "OWNER",
        "issue_url": f"https://api.github.com/repos/{repo}/issues/9",
        "body": f"Accept CRITICAL {digest} until {expiry} because synthetic test",
        "created_at": now.isoformat(),
        "updated_at": now.isoformat(),
    }

    def run(candidate=images, *, recheck=True):
        gate.approve(repo, ("publish.yml",), source, candidate, issue="9", recheck=recheck)

    def rejected(call):
        try:
            call()
        except ValueError:
            return
        raise AssertionError("Unexpected approval")

    with tempfile.TemporaryDirectory() as directory:
        env = {
            "RUNNER_TEMP": directory,
            "GITHUB_REPOSITORY": repo,
            "GITHUB_WORKFLOW_REF": workflow,
            "GITHUB_WORKFLOW_SHA": source,
            "GITHUB_SHA": source,
            "GITHUB_RUN_ID": "123",
            "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_ACTOR": gate.OWNER,
            "GITHUB_ACTOR_ID": str(gate.OWNER_ID),
            "GITHUB_TRIGGERING_ACTOR": gate.OWNER,
            "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_REF": "refs/heads/main",
        }
        with (
            patch.dict(os.environ, env, clear=True),
            patch.object(gate, "read_comments") as read,
            patch.object(gate, "datetime", wraps=datetime) as clock,
        ):
            clock.now.return_value = now
            read.return_value = [comment]
            with patch.object(gate.time, "monotonic", side_effect=[0, 299, 300]):
                rejected(lambda: run(recheck=False))
            read.side_effect = gate.TemporaryUnavailable(301)
            rejected(lambda: run(recheck=False))
            read.side_effect = None
            read.return_value = [comment, comment]
            rejected(lambda: run(recheck=False))
            outsider = {**comment, "user": {**comment["user"], "id": 0}}
            with patch.object(gate.time, "sleep") as pause:
                read.side_effect = [
                    TimeoutError(),
                    gate.TemporaryUnavailable(20),
                    [outsider, comment],
                ]
                run(recheck=False)
                assert [call.args for call in pause.call_args_list] == [(15,), (20,)]
            read.side_effect = None
            read.return_value = comment
            run()
            for changed in (
                {"candidate": ["sha256:" + "d" * 64, "c" * 64]},
                {"candidate": ["sha256:" + "b" * 64, "d" * 64]},
            ):
                rejected(lambda changed=changed: run(changed))
            for key, value in (
                ("GITHUB_RUN_ATTEMPT", "2"),
                ("GITHUB_RUN_ID", "124"),
                ("GITHUB_ACTOR_ID", "0"),
                ("GITHUB_REF", "refs/heads/other"),
            ):
                with patch.dict(os.environ, {key: value}):
                    rejected(run)
            for changed in (
                {"user": None},
                {"user": {**comment["user"], "id": 0}},
                {"updated_at": expiry},
                {"body": comment["body"] + "."},
                {"issue_url": "other"},
            ):
                read.return_value = {**comment, **changed}
                rejected(run)
            read.return_value = comment
            clock.now.return_value = datetime.fromisoformat(expiry)
            with pytest.raises(ValueError, match="expired"):
                run()
            clock.now.return_value = now
            run()
            rejected(
                lambda: gate.decision(
                    {**comment, "body": comment["body"].split(" because")[0]}, digest, now
                )
            )


def test_edge_publication_contract_is_locked() -> None:
    workflow = _workflow(EDGE_PATH)
    trigger = _mapping(workflow.get("on"), "edge trigger")
    assert set(trigger) == {"workflow_dispatch"}
    assert workflow.get("permissions") == {"contents": "read"}

    publish = _publish_job(workflow)
    assert publish.get("permissions") == {"contents": "read", "packages": "write"}
    checkout_with = _mapping(_checkout(publish).get("with"), "edge checkout with")
    assert checkout_with.get("persist-credentials") == "false"

    main_guard = _script_containing(publish, "refs/heads/main")
    metadata = _script_containing(publish, "source_sha=$GITHUB_SHA")
    queued_guard = _script_containing(publish, "refusing stale queued edge build")
    build = _script_containing(publish, "SOURCE_REVISION=${GITHUB_SHA}")
    smoke = _script_containing(publish, "--security-opt no-new-privileges:true")
    publish_immutable = _script_containing(publish, 'sha_tag="sha-${SOURCE_SHA}"')
    pre_publish_guard = _script_containing(publish, "refusing stale edge publication")
    pre_promote_guard = _script_containing(publish, "main advanced during publication")
    promote = _script_containing(publish, '--tag "${image}:edge-amd64"')

    _assert_contains(main_guard, "GITHUB_REF", "refs/heads/main")
    _assert_contains(metadata, "GITHUB_SHA", "source_sha=")
    _assert_contains(queued_guard, "branches/main", "SOURCE_SHA")
    _assert_contains(build, '--label "org.opencontainers.image.revision=${GITHUB_SHA}"')
    _assert_contains(
        smoke,
        "--read-only",
        "--cap-drop ALL",
        "--security-opt no-new-privileges:true",
    )
    _assert_contains(pre_publish_guard, "branches/main", "SOURCE_SHA")
    _assert_contains(
        publish_immutable,
        'sha_tag="sha-${SOURCE_SHA}"',
        'resolved_ref="${image}@${digest}"',
        "resolved_id",
        "local_id",
    )
    _assert_contains(pre_promote_guard, "branches/main", "SOURCE_SHA")
    assert promote.index("--recheck") < promote.index("docker buildx imagetools create")
    _assert_contains(
        promote,
        'source_ref="${image}@${IMAGE_DIGEST}"',
        '--tag "${image}:edge"',
        '--tag "${image}:edge-amd64"',
        "sha_digest",
    )
    assert '--tag "${image}:stable"' not in promote
    assert '--tag "${image}:latest"' not in promote


def test_stable_publication_contract_is_locked() -> None:
    workflow = _workflow(STABLE_PATH)
    trigger = _mapping(workflow.get("on"), "stable trigger")
    assert set(trigger) == {"workflow_dispatch"}
    dispatch = _mapping(trigger.get("workflow_dispatch"), "stable workflow_dispatch")
    inputs = _mapping(dispatch.get("inputs"), "stable inputs")
    version = _mapping(inputs.get("version"), "version input")
    assert version.get("required") == "true"
    assert _mapping(inputs.get("source_sha"), "approved SHA").get("required") == "true"
    recovery = _mapping(inputs.get("recover_digest"), "recovery input")
    assert recovery.get("required") == "false"
    assert _mapping(inputs.get("recover_image_id"), "original image ID").get("required") == "false"
    assert workflow.get("permissions") == {"contents": "read"}

    publish = _publish_job(workflow)
    assert publish.get("permissions") == {"contents": "read", "packages": "write"}
    checkout_with = _mapping(_checkout(publish).get("with"), "stable checkout with")
    assert checkout_with.get("persist-credentials") == "false"
    assert checkout_with.get("fetch-depth") == "0"
    assert checkout_with.get("ref") == "${{ github.sha }}"
    assert publish["env"] == {
        "VERSION": "${{ inputs.version }}",
        "SOURCE_SHA": "${{ inputs.source_sha }}",
        "POLICY_SHA": "${{ github.workflow_sha }}",
        "RECOVER_DIGEST": "${{ inputs.recover_digest }}",
        "RECOVER_IMAGE_ID": "${{ inputs.recover_image_id }}",
    }
    guard = 'python -I "$RUNNER_TEMP/check_stable_release.py"'
    metadata = _script_containing(publish, "git switch --detach")
    load_policy = 'git show "$POLICY_SHA:scripts/check_stable_release.py"'
    assert metadata.index(load_policy) < metadata.index(guard)
    assert metadata.index(guard) < metadata.index('git switch --detach "$SOURCE_SHA"')
    _assert_contains(metadata, 'test "$(git rev-parse HEAD)" = "$SOURCE_SHA"')
    build = _script_containing(publish, "SOURCE_REVISION=${SOURCE_SHA}")
    smoke = _script_containing(publish, "127.0.0.1:18791:8080")
    publish_version = _script_containing(publish, 'version_ref="${image}:${VERSION}"')
    promote = _script_containing(publish, '--tag "${image}:stable-amd64"')

    assert publish_version.index(guard) < publish_version.index('docker push "$version_ref"')
    assert (
        promote.index(guard)
        < promote.index("--recheck")
        < promote.index("docker buildx imagetools create")
    )
    _assert_contains(
        build,
        '--build-arg "SOURCE_REVISION=${SOURCE_SHA}"',
        '--label "org.opencontainers.image.revision=${SOURCE_SHA}"',
        '--label "org.opencontainers.image.version=${VERSION}"',
    )
    _assert_contains(
        smoke,
        "--read-only",
        "--cap-drop ALL",
        "--security-opt no-new-privileges:true",
    )
    _assert_contains(
        build, 'docker pull --platform linux/amd64 "$ref"', '"$SOURCE_SHA"', '"$VERSION"'
    )
    _assert_contains(publish_version, '"$digest" != "$RECOVER_DIGEST"', "recovery requires")
    assert build.index('test "$tag_digest" = "$RECOVER_DIGEST"') < build.index("docker pull")
    assert "retrying" not in promote
    assert promote.count("docker buildx imagetools create") == 1
    _assert_contains(
        publish_version,
        'version_ref="${image}:${VERSION}"',
        'resolved_ref="${image}@${digest}"',
        "resolved_id",
        "local_id",
    )
    assert promote.index("immutable version tag changed before") < promote.index(
        "imagetools create"
    )
    assert promote.index("imagetools create") < promote.index(
        "immutable version tag changed during"
    )
    _assert_contains(
        promote,
        'source_ref="${image}@${IMAGE_DIGEST}"',
        '--tag "${image}:stable"',
        '--tag "${image}:stable-amd64"',
        '--tag "${image}:latest"',
        "version_digest",
    )
    assert '--tag "${image}:edge"' not in promote


@pytest.mark.parametrize(
    ("version", "tags", "recovery", "selected"),
    [
        ("v0.1.10", "v0.1.9 release-0.1.10", False, "release-0.1.10"),
        ("v0.10.0", "v0.9.9 release-0.10.0", False, "release-0.10.0"),
        ("v1.0.0", "v0.99.99 release-1.0.0", True, "release-1.0.0"),
        ("v0.1.3", "v0.1.3", True, "v0.1.3"),
        ("v0.1.3", "v0.1.3", False, None),
        ("v0.1.3", "v0.1.3 release-0.1.4", True, None),
        ("v0.1.4", "release-0.1.4 v0.1.10", False, None),
        ("v0.1.4", "release-0.1.4 release-999.0.0", False, None),
        ("v0.1.4", "v0.1.4 release-0.1.4", True, None),
        ("v0.1.4", "v0.1.3 release-0.1.3 release-0.1.4", False, None),
        ("v0.1.4", "release-0.1.4 release-0.1.5-beta v0.1.07", False, "release-0.1.4"),
        ("v0.1.4", "", False, None),
    ],
)
def test_stable_git_tag_selection(
    version: str, tags: str, recovery: bool, selected: str | None
) -> None:
    from scripts.check_stable_release import select_ref

    refs = {f"refs/tags/{tag}": "a" * 40 for tag in tags.split()}
    if selected:
        assert select_ref(refs, version, recovery) == f"refs/tags/{selected}"
    else:
        with pytest.raises(SystemExit):
            select_ref(refs, version, recovery)


@pytest.mark.parametrize(
    "version",
    [
        "v01.1.4",
        "v0.01.4",
        "v0.1.04",
        "v0.1.4-beta",
        "v0.1.4+meta",
        "v0.1",
        "v0.1.4/extra",
        "0.1.4",
        "release-0.1.4",
        "v0.1.4\n",
        "v0.3.0b1",
    ],
)
def test_stable_rejects_noncanonical_manual_versions(version: str) -> None:
    from scripts.check_stable_release import select_ref

    with pytest.raises(SystemExit):
        select_ref({"refs/tags/release-0.1.4": "a" * 40}, version, False)


def test_stable_revalidates_current_git_and_package(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts import check_stable_release

    source, main, tag_object = "a" * 40, "b" * 40, "c" * 40
    ref = "refs/tags/release-0.1.4"
    remote = {"refs/heads/main": main, ref: tag_object}
    local = {ref: tag_object, ref + "^{commit}": source}
    files = {
        source + ":pyproject.toml": '[project]\nversion = "0.1.4"',
        source + ":src/news_bulletin_playlist/__init__.py": '__version__ = "0.1.4"',
    }

    def git(*args: str) -> str:
        match args:
            case ("ls-remote", "--refs", "origin", *patterns):
                assert patterns == ["refs/heads/main", "refs/tags/v*", "refs/tags/release-*"]
                return "\n".join(f"{oid}\t{name}" for name, oid in remote.items())
            case ("show-ref", "--verify", "--hash", name) | ("rev-parse", "--verify", name):
                return local[name]
            case ("show", path):
                return files[path]
            case ("merge-base", "--is-ancestor", candidate, policy):
                assert (candidate, policy) == (source, main)
                return ""
        raise AssertionError(args)

    monkeypatch.setattr(check_stable_release, "git", git)
    for key, value in {
        "VERSION": "v0.1.4",
        "SOURCE_SHA": source,
        "POLICY_SHA": main,
        "GITHUB_SHA": main,
        "RECOVER_DIGEST": "",
        "RECOVER_IMAGE_ID": "",
    }.items():
        monkeypatch.setenv(key, value)
    check_stable_release.validate()
    for key, value in (
        ("SOURCE_SHA", "d" * 40),
        ("SOURCE_SHA", "main"),
        ("GITHUB_SHA", source),
        ("RECOVER_DIGEST", "sha256:" + "f" * 64),
        ("RECOVER_IMAGE_ID", "bad"),
    ):
        with monkeypatch.context() as change, pytest.raises(SystemExit):
            change.setenv(key, value)
            check_stable_release.validate()
    for mapping, name, value in (
        (remote, "refs/heads/main", source),
        (remote, ref, source),
        (remote, "refs/tags/release-0.1.10", source),
        (remote, "refs/tags/v0.1.4", source),
        (local, ref + "^{commit}", main),
        (files, source + ":pyproject.toml", '[project]\nversion = "0.3.0b1"'),
        (files, source + ":src/news_bulletin_playlist/__init__.py", '__version__ = "0.1.5"'),
    ):
        with monkeypatch.context() as change, pytest.raises(SystemExit):
            change.setitem(mapping, name, value)
            check_stable_release.validate()
    del remote[ref]
    with pytest.raises(SystemExit):
        check_stable_release.validate()


def test_stable_recovery_never_creates_or_overwrites_a_version(tmp_path: Path) -> None:
    job = _publish_job(_workflow(STABLE_PATH))
    publish = _script_containing(job, 'version_ref="${image}:${VERSION}"')
    recover = _script_containing(job, 'docker pull --platform linux/amd64 "$ref"')
    promote = _script_containing(job, 'source_ref="${image}@${IMAGE_DIGEST}"')
    (tmp_path / "check_stable_release.py").write_text(
        'import os, sys\nsys.exit(int(os.environ["BLOCK"]))\n'
    )
    docker = tmp_path / "docker"
    docker.write_text(
        """#!/bin/bash
case "$1" in
  buildx)
    if [[ -z "$EXISTING" ]]; then echo "manifest unknown" >&2; exit 1; fi
    if [[ "$3" == create ]]; then touch "$RUNNER_TEMP/promoted"; exit 0; fi
    printf '"%s"\\n' "$EXISTING" ;;
  image)
    case "$5" in
      *Architecture*) echo "$PLATFORM" ;;
      *revision*) echo "$REVISION" ;;
      *version*) echo "$RELEASE" ;;
      *) echo "$LOCAL_ID" ;;
    esac ;;
  push|tag) touch "$RUNNER_TEMP/written" ;;
  pull) exit 0 ;;
  *) exit 1 ;;
esac
"""
    )
    docker.chmod(0o755)
    digest = "sha256:" + "a" * 64
    image_id = "sha256:" + "c" * 64
    (tmp_path / "publication-image-id.txt").write_text(image_id)
    (tmp_path / "check-image-vulnerabilities.sh").write_bytes(
        (STABLE_PATH.parents[2] / "scripts/check-image-vulnerabilities.sh").read_bytes()
    )
    (tmp_path / "publication-vulnerabilities.json").write_text(
        json.dumps(
            {
                "SchemaVersion": 2,
                "ArtifactType": "container_image",
                "ArtifactName": "news-bulletin-playlist:stable-candidate",
                "Metadata": {"ImageID": image_id},
                "Results": [
                    {"Class": "os-pkgs", "Packages": [{"Name": "libc6"}]},
                    {
                        "Class": "lang-pkgs",
                        "Type": "python-pkg",
                        "Packages": [{"Name": "Babel"}, {"Name": "Pillow"}],
                    },
                ],
            }
        )
    )
    env = {
        "PATH": f"{tmp_path}:{Path(sys.executable).parent}:/usr/bin:/bin",
        "BLOCK": "0",
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_OUTPUT": str(tmp_path / "outputs"),
        "LOCAL_ID": image_id,
        "IMAGE_NAME": "ghcr.io/experience83/news-bulletin-playlist",
        "VERSION": "v1.2.3",
        "RECOVER_DIGEST": digest,
        "RECOVER_IMAGE_ID": image_id,
        "SOURCE_SHA": "d" * 40,
        "REVISION": "d" * 40,
        "RELEASE": "v1.2.3",
        "PLATFORM": "linux/amd64",
        "VERSION_REF": "ghcr.io/experience83/news-bulletin-playlist:v1.2.3",
        "IMAGE_DIGEST": digest,
        "GITHUB_RUN_ID": "15",
        "GITHUB_RUN_ATTEMPT": "1",
        "EVIDENCE_ID": "27",
        "EVIDENCE_SHA256": "e" * 64,
    }
    for field in ("EVIDENCE_ID", "EVIDENCE_SHA256"):
        result = subprocess.run(
            ["bash", "-c", publish],
            env={**env, field: "", "EXISTING": "", "RECOVER_DIGEST": ""},
            capture_output=True,
            check=False,
        )
        assert result.returncode != 0
        assert not (tmp_path / "written").exists()
    for existing in (digest, "", "sha256:" + "b" * 64):
        result = subprocess.run(
            ["bash", "-c", publish],
            env={**env, "EXISTING": existing},
            capture_output=True,
            check=False,
        )
        assert (result.returncode == 0) == (existing == digest)
        assert b"stable-evidence " not in result.stdout
        assert not (tmp_path / "written").exists()
        result = subprocess.run(
            ["bash", "-c", promote],
            env={**env, "EXISTING": existing},
            capture_output=True,
            check=False,
        )
        assert (result.returncode == 0) == (existing == digest)
        assert (tmp_path / "promoted").exists() == (existing == digest)
        (tmp_path / "promoted").unlink(missing_ok=True)

    original = subprocess.run(
        ["bash", "-c", publish],
        env={**env, "EXISTING": digest, "RECOVER_DIGEST": "", "RECOVER_IMAGE_ID": ""},
        capture_output=True,
        check=True,
    )
    receipts = [
        line
        for line in original.stdout.decode().splitlines()
        if line.startswith("stable-evidence ")
    ]
    assert receipts == [f"stable-evidence 15 1 27 {'e' * 64} {'d' * 40} {image_id} v1.2.3 {digest}"]
    assert not (tmp_path / "written").exists()

    # A failed final check must stop both kinds of registry writes.
    for script, existing in ((publish, ""), (promote, digest)):
        result = subprocess.run(
            ["bash", "-c", script],
            env={**env, "BLOCK": "1", "EXISTING": existing, "RECOVER_DIGEST": ""},
            capture_output=True,
            check=False,
        )
        assert result.returncode != 0
        assert not (tmp_path / "promoted").exists()
        assert not (tmp_path / "written").exists()

    for change in (
        {"RECOVER_DIGEST": ""},
        {"RECOVER_IMAGE_ID": ""},
        {"RECOVER_IMAGE_ID": "invalid"},
        {"LOCAL_ID": "sha256:" + "f" * 64},
        {"PLATFORM": "linux/arm64"},
        {"REVISION": "e" * 40},
        {"RELEASE": "v1.2.2"},
        {},
    ):
        result = subprocess.run(
            ["bash", "-c", recover],
            env={**env, "EXISTING": digest, **change},
            capture_output=True,
            check=False,
        )
        assert (result.returncode == 0) == (not change)
        assert (tmp_path / "written").exists() == (not change)


def test_stable_vulnerability_gate_precedes_registry_login() -> None:
    steps = _steps(_publish_job(_workflow(STABLE_PATH)))
    names = [step.get("name") for step in steps]
    scan = names.index("Scan the exact tested stable image for OS and Python vulnerabilities")
    gate = names.index("Enforce critical image vulnerability policy before registry login")
    assert names.index("Stop stable candidate") < scan < gate < names.index("Log in to GHCR")
    config = _mapping(steps[scan].get("with"), "Trivy inputs")
    assert config["image-ref"] == "news-bulletin-playlist:stable-candidate"
    assert config["cache"] == "false"
    assert _publish_job(_workflow(STABLE_PATH))["env"]["POLICY_SHA"] == "${{ github.workflow_sha }}"
    evidence = str(steps[names.index("Collect exact publication scan evidence")]["run"])
    _assert_contains(evidence, 'git show "$POLICY_SHA:scripts/check-image-vulnerabilities.sh"')
    _assert_contains(str(steps[gate]["run"]), "enforce")
