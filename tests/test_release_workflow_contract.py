from __future__ import annotations

import subprocess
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
    gate = names.index("Enforce fixable-critical image vulnerability policy before registry login")
    assert gate < names.index("Log in to GHCR")
    audit = str(steps[gate]["run"])
    _assert_contains(
        audit,
        "publication-vulnerabilities.json",
        "enforce",
        ' "$(cat "$RUNNER_TEMP/publication-image-id.txt")"',
    )
    publish = _script_containing(_publish_job(workflow), "local_id=")
    _assert_contains(publish, "publication-image-id.txt", "docker image inspect", '= "$local_id"')
    if channel == "stable":
        tag = str(steps[names.index("Validate exact stable release tag")]["run"])
        for version in ("v1.2.3", "v01.2.3", "v1.2.3-beta", "main", ""):
            result = subprocess.run(
                ["bash", "-c", tag], env={"VERSION": version}, capture_output=True, check=False
            )
            assert (result.returncode == 0) == (version == "v1.2.3")
        assert names.index("Validate exact stable release tag") < steps.index(
            _checkout(_publish_job(workflow))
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
    recovery = _mapping(inputs.get("recover_digest"), "recovery input")
    assert recovery.get("required") == "false"
    assert _mapping(inputs.get("recover_image_id"), "original image ID").get("required") == "false"
    assert workflow.get("permissions") == {"contents": "read"}

    publish = _publish_job(workflow)
    assert publish.get("permissions") == {"contents": "read", "packages": "write"}
    checkout_with = _mapping(_checkout(publish).get("with"), "stable checkout with")
    assert checkout_with.get("persist-credentials") == "false"
    assert checkout_with.get("fetch-depth") == "0"
    assert checkout_with.get("ref") == "refs/tags/${{ inputs.version }}"

    validate_tag = _script_containing(publish, "stable publication requires exact SemVer")
    metadata = _script_containing(publish, "refs/tags/${VERSION}^{commit}")
    main_history = _script_containing(publish, "git merge-base --is-ancestor")
    newest_tag = str(
        next(
            step["run"]
            for step in _steps(publish)
            if step.get("name") == "Require this to be the newest stable SemVer tag"
        )
    )
    build = _script_containing(publish, "SOURCE_REVISION=${SOURCE_SHA}")
    smoke = _script_containing(publish, "127.0.0.1:18791:8080")
    revalidate = _script_containing(publish, "release tag moved after validation")
    publish_version = _script_containing(publish, 'version_ref="${image}:${VERSION}"')
    pre_promote = _script_containing(publish, "release authorization changed during publication")
    promote = _script_containing(publish, '--tag "${image}:stable-amd64"')

    _assert_contains(validate_tag, "^v(0|[1-9][0-9]*)", "VERSION")
    _assert_contains(metadata, 'source_sha="$(git rev-parse HEAD)"', "tag_sha=")
    _assert_contains(main_history, "refs/remotes/origin/main", "SOURCE_SHA")
    _assert_contains(newest_tag, "git tag --list 'v*'", "refs/remotes/origin/main")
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
    _assert_contains(revalidate, "commits/${VERSION}", "branches/main", "SOURCE_SHA")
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
    _assert_contains(pre_promote, "commits/${VERSION}", "branches/main", "SOURCE_SHA")
    assert pre_promote.index("git fetch --no-recurse-submodules --tags origin") < pre_promote.index(
        "git tag --list"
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


def test_stable_recovery_never_creates_or_overwrites_a_version(tmp_path: Path) -> None:
    job = _publish_job(_workflow(STABLE_PATH))
    publish = _script_containing(job, 'version_ref="${image}:${VERSION}"')
    recover = _script_containing(job, 'docker pull --platform linux/amd64 "$ref"')
    promote = _script_containing(job, 'source_ref="${image}@${IMAGE_DIGEST}"')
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
    env = {
        "PATH": f"{tmp_path}:/usr/bin:/bin",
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
    }
    for existing in (digest, "", "sha256:" + "b" * 64):
        result = subprocess.run(
            ["bash", "-c", publish],
            env={**env, "EXISTING": existing},
            capture_output=True,
            check=False,
        )
        assert (result.returncode == 0) == (existing == digest)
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
    gate = names.index("Enforce fixable-critical image vulnerability policy before registry login")
    assert names.index("Stop stable candidate") < scan < gate < names.index("Log in to GHCR")
    config = _mapping(steps[scan].get("with"), "Trivy inputs")
    assert config["image-ref"] == "news-bulletin-playlist:stable-candidate"
    assert config["cache"] == "false"
    assert steps[gate].get("env") == {"POLICY_SHA": "${{ github.workflow_sha }}"}
    script = str(steps[gate]["run"])
    _assert_contains(
        script, 'git show "$POLICY_SHA:scripts/check-image-vulnerabilities.sh"', "enforce"
    )
