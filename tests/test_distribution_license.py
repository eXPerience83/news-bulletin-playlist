"""Public distribution metadata must agree across the project and container."""

import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_mit_license_and_project_metadata() -> None:
    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    metadata = project["project"]

    assert license_text.startswith("MIT License\n")
    assert "Copyright (c) 2026 Roberto Ribes" in license_text
    assert metadata["license"] == "MIT"
    assert metadata["license-files"] == ["LICENSE"]
    assert metadata["authors"] == [{"name": "Roberto Ribes"}]


def test_container_includes_distribution_license() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert 'org.opencontainers.image.licenses="MIT"' in dockerfile
    assert 'org.opencontainers.image.authors="Roberto Ribes"' in dockerfile
    assert "COPY pyproject.toml README.md LICENSE ./" in dockerfile
    assert "COPY LICENSE /usr/share/licenses/news-bulletin-playlist/LICENSE" in dockerfile


def test_container_source_guide_is_discoverable() -> None:
    guide = (ROOT / "docs/RELEASE_CHANNELS.md").read_text(encoding="utf-8")
    link = (
        "https://github.com/eXPerience83/news-bulletin-playlist/blob/main/"
        "docs/RELEASE_CHANNELS.md#container-sources-and-notices"
    )
    assert "## Container sources and notices" in guide
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert f'org.opencontainers.image.documentation="{link}"' in dockerfile
    assert f'Sources and notices: {link}"' in dockerfile
    assert (
        'org.opencontainers.image.source="https://github.com/eXPerience83/news-bulletin-playlist"'
        in dockerfile
    )
    for path in ("README.md", "compose.yaml", "deploy/truenas.yaml", "THIRD_PARTY_NOTICES.txt"):
        assert link in (ROOT / path).read_text(encoding="utf-8")


def test_container_copies_only_the_installed_environment_between_equal_bases() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    builder, runtime = dockerfile.split(" AS runtime\n")
    bases = [
        line.split()[1]
        for line in dockerfile.splitlines()
        if line.split() and line.split()[0].upper() == "FROM"
    ]
    assert len(bases) == 2 and bases[0] == bases[1]
    assert "uv pip install --no-cache --python /opt/venv/bin/python ." in builder
    assert "COPY --from=builder /opt/venv /opt/venv" in runtime
    assert "RUN --network=none" in runtime
    assert "/wheels" not in dockerfile
    assert "/tmp/uv" not in runtime


def test_publishers_check_the_reviewed_sources_before_writing() -> None:
    workflows = ROOT / ".github/workflows"
    script = (ROOT / "scripts/check-container-sources.sh").read_text()
    guide = (ROOT / "docs/RELEASE_CHANNELS.md").read_text()
    for line in script.splitlines():
        if line.startswith("check_release "):
            _, tag, digest = line.split()
            assert tag in guide and digest in guide
    assert script.count("check_release debian-trixie-files-") == 3
    assert "debian-trixie-files-1f72d0638d17" in script
    assert "python-build-standalone-20261208" in script
    assert "Python-3.15.3.tar.xz" in script
    assert "56662f9aa410e0477977b21dcda5f81884e5e0083c915e7259d2f4ccde4fb1a8" in script
    assert "56662f9aa410e0477977b21dcda5f81884e5e0083c915e7259d2f4ccde4fb1a8" in guide

    ci = (workflows / "container.yml").read_text()
    assert 'bash scripts/check-container-sources.sh "$image"\n' in ci
    for channel in ("edge", "beta", "stable", "pr-candidate-worker"):
        workflow = (workflows / f"publish-{channel}-amd64.yml").read_text()
        assert workflow.index("check-container-sources.sh") < workflow.index("docker push ")
        if channel == "pr-candidate-worker":
            build = workflow.split("  build:\n")[1].split("  audit:\n")[0]
            assert "POLICY_SHA: ${{ github.workflow_sha }}" in build
            assert "scripts/check-container-sources.sh THIRD_PARTY_NOTICES.txt" in build
            assert build.index("contents/$file?ref=$POLICY_SHA") < build.index(
                "Checkout the exact pull-request head"
            )
            assert (
                build.index("docker build ")
                < build.index("news-bulletin-playlist:candidate publish")
                < build.index("docker run ")
                < build.index("docker save ")
            )
            audit = workflow.split("  audit:\n")[1].split("  publish:\n")[0]
            assert 'bash scripts/check-container-sources.sh "$IMAGE_REF" publish' in audit
        else:
            assert f"news-bulletin-playlist:{channel}-candidate publish" in workflow


def test_candidate_checks_are_offline_and_reject_changed_bytes(tmp_path: Path) -> None:
    script = (ROOT / "scripts/check-container-sources.sh").read_text()
    # Test the original digest comparison against a small, known fixture.
    script = script.replace(
        "48c720d78ad921e2f6d948ee4bf6d2e4bf5e2249e52a67a07f501c5a8b599815",
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
    )
    (tmp_path / "sqv").write_bytes(b"abc")
    (tmp_path / "THIRD_PARTY_NOTICES.txt").write_bytes(
        (ROOT / "THIRD_PARTY_NOTICES.txt").read_bytes()
    )
    stub = """fixture=$2
    docker() {
        case "$1" in
            image) if [[ "$5" == *Architecture* ]]; then echo linux/amd64; else echo "$guide"; fi ;;
            create) echo local ;;
            cp) tar -C "$fixture" -cf - "${2##*/}" ;;
            rm) : ;;
            *) return 1 ;;
        esac
    }
    curl() { echo network >&2; return 1; }
    set -- "$1"
    """
    for file, expected in ((None, 0), ("sqv", 1), ("THIRD_PARTY_NOTICES.txt", 1)):
        if file:
            (tmp_path / file).write_bytes(b"changed")
        result = subprocess.run(
            ["bash", "-c", stub + script, "check-container-sources.sh", "local", str(tmp_path)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        assert "network" not in result.stderr
        assert result.returncode == expected, result.stderr
        if file == "sqv":
            (tmp_path / file).write_bytes(b"abc")
