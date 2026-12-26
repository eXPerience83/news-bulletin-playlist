"""Public distribution metadata must agree across the project and container."""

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
