"""Public distribution metadata must agree across the project and container."""

import io
import json
import tarfile
import tomllib
from copy import deepcopy
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from scripts import check_container_sources as sources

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
    guide = (ROOT / "docs/RELEASE_CHANNELS.md").read_text()
    policy = json.loads((ROOT / "scripts/container-sources.json").read_text())
    for tag, digest in policy["manifests"].items():
        assert tag in guide and digest in guide
    assert policy["cpython"][1] == "Python-3.15.3.tar.xz"
    assert policy["cpython"][3] in guide
    ci = (workflows / "container.yml").read_text()
    assert "check-container-sources.sh news-bulletin-playlist:ci inventory" in ci
    for channel in ("edge", "beta", "stable"):
        workflow = (workflows / f"publish-{channel}-amd64.yml").read_text()
        command = f"check-container-sources.sh news-bulletin-playlist:{channel}-candidate publish"
        gate = workflow.index(command)
        assert gate < workflow.index("Log in to GHCR") < workflow.index("docker push ")
        if channel != "beta":
            assert gate < workflow.index("docker buildx imagetools create")
        assert command + ' "$(cat "$RUNNER_TEMP/publication-image-id.txt")"' in workflow
        if channel == "stable":
            assert 'git show "$POLICY_SHA:scripts/container-sources.json"' in workflow
            assert 'git show "$POLICY_SHA:scripts/check_container_sources.py"' in workflow
            assert workflow.index('docker pull --platform linux/amd64 "$ref"') < gate


@pytest.fixture
def reviewed():
    policy = json.loads((ROOT / "scripts/container-sources.json").read_text())
    candidate = {
        "packages": deepcopy(policy["packages"]),
        "runtime": policy["runtime"].copy(),
        "bases": [policy["base"]] * 2,
        "layers": [*policy["layers"], *["sha256:" + "1" * 64] * 5],
        "links": {name: ["", ""] for name in policy["packages"]},
    }
    for i, key in enumerate(("built_using", "static_built_using")):
        candidate["links"]["sqv"][i] = ", ".join(
            f"{name} (= {version})" for name, version in (x.split() for x in policy[key])
        )
    return policy, candidate


def test_python_digest_refresh_uses_previous_evidence(reviewed) -> None:
    policy, candidate = reviewed
    old = policy["base"].split("@")[0] + "@sha256:" + "a" * 64
    previous = {**policy, "base": old}
    sources.check_digest_refresh(candidate, policy, previous)
    unpinned = old.split("@")[0]
    with pytest.raises(ValueError, match="pinned Python digest"):
        sources.check_digest_refresh(
            {**candidate, "bases": [unpinned] * 2}, {**policy, "base": unpinned}, previous
        )
    with pytest.raises(ValueError, match="Base or inherited layers"):
        sources.check_digest_refresh(candidate, previous, previous)
    candidate["bases"][0] = old
    with pytest.raises(ValueError, match="Base or inherited layers"):
        sources.check_digest_refresh(candidate, policy, previous)
    candidate["bases"][0] = policy["base"]
    candidate["layers"][0] = "sha256:" + "b" * 64
    with pytest.raises(ValueError, match="Base or inherited layers"):
        sources.check_digest_refresh(candidate, policy, previous)
    changed = {**policy, "layers": candidate["layers"][: len(previous["layers"])]}
    assert not sources.differences(candidate, changed)
    with pytest.raises(ValueError, match="also changed reviewed evidence"):
        sources.check_digest_refresh(candidate, changed, previous)


def test_notice_change_without_version_change_and_source_delta(reviewed) -> None:
    policy, candidate = reviewed
    candidate["packages"]["bash"][-1] = "f" * 64
    candidate["packages"].pop("coreutils")
    candidate["packages"]["new"] = candidate["packages"]["bash"].copy()
    changes = sources.differences(candidate, policy)
    assert any("bash notice SHA-256" in row for row in changes)
    assert any("Removed packages coreutils" in row for row in changes)
    assert any("Added packages new" in row for row in changes)
    assert len(changes) == 3


def test_candidate_changes_are_local_and_exact(reviewed) -> None:
    policy, candidate = reviewed
    assert sources.differences(candidate, policy) == []
    candidate["layers"].append(sources.EMPTY_LAYER)
    assert sources.differences(candidate, policy) == []
    candidate["layers"][-1] = "sha256:" + "2" * 64
    assert sources.differences(candidate, policy) == ["Base or inherited layers changed"]
    candidate["layers"].pop()
    candidate["packages"]["libgdbm6t64"][3] = "1.24-3"
    candidate["packages"]["passwd"][3] = "1:4.17.4-2"
    candidate["packages"]["coreutils"][0] = "9.7-4"
    candidate["packages"]["libc6"][1] = "arm64"
    candidate["packages"]["bash"][-1] = None
    candidate["links"]["sqv"][1] = ""
    candidate["layers"][0] = "sha256:" + "b" * 64
    for path in candidate["runtime"]:
        if path.endswith("/sqv") or "libpython" in path or "pillow.libs/" in path:
            candidate["runtime"][path] = "changed"
    changes = sources.differences(candidate, policy)
    for name in (
        "libgdbm",
        "passwd",
        "coreutils",
        "libc6",
        "bash",
        "static_built_using",
        "inherited",
        "/sqv",
        "libpython",
        "pillow.libs",
    ):
        assert any(name in change for change in changes)
    candidate["layers"][:4] = policy["layers"]
    candidate["bases"][0] = "python:other"
    assert "Base or inherited layers changed" in sources.differences(candidate, policy)


@pytest.mark.parametrize("cycle", [False, True])
def test_copyright_aliases_are_order_independent(monkeypatch, cycle) -> None:
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as tar:
        for name, target in (("a", "b"), ("b", "a" if cycle else "c")):
            entry = tarfile.TarInfo(f"doc/{name}")
            entry.type = tarfile.SYMTYPE
            entry.linkname = target
            tar.addfile(entry)
        notice = tarfile.TarInfo("doc/c/copyright")
        notice.size = 3
        tar.addfile(notice, io.BytesIO(b"abc"))
    proc = MagicMock()
    proc.__enter__.return_value = proc
    proc.stdout = io.BytesIO(data.getvalue())
    proc.wait.return_value = 0
    monkeypatch.setattr(sources.subprocess, "Popen", lambda *args, **kwargs: proc)
    if cycle:
        with pytest.raises(ValueError, match="Cyclic copyright alias"):
            sources.fingerprints("fixture", "/usr/share/doc")
    else:
        assert sources.fingerprints("fixture", "/usr/share/doc") == {
            f"{name}/copyright": sources.sha(b"abc") for name in "abc"
        }


def test_dpkg_versions_epochs_and_build_links() -> None:
    rows, links, names = sources.installed(
        b"Package: sqv\nStatus: install ok installed\nArchitecture: amd64\n"
        b"Version: 1.3.0-3+b2\nSource: rust-sequoia-sqv (1.3.0-3)\n"
        b"Built-Using: rustc (= 1.85.0+dfsg3-1)\n\n"
        b"Package: login.defs\nStatus: hold ok installed\nArchitecture: all\n"
        b"Source: shadow\nVersion: 1:4.17.5-0+deb13u1\n"
    )
    assert rows["sqv"] == ["1.3.0-3+b2", "amd64", "rust-sequoia-sqv", "1.3.0-3"]
    assert rows["login.defs"][-2:] == ["shadow", "1:4.17.5-0+deb13u1"]
    assert links["sqv"][0] == "rustc (= 1.85.0+dfsg3-1)"
    assert names["sqv"] == "sqv"


def test_held_package_cannot_escape_inventory(reviewed) -> None:
    policy, candidate = reviewed
    status = (
        b"Package: extra\nStatus: hold ok installed\nArchitecture: amd64\nVersion: 1.0-1\n"
        b"Built-Using: other (= 2.0-1)\n\n"
        b"Package: old\nStatus: deinstall ok config-files\n"
    )
    packages, links, _ = sources.installed(status)
    assert set(packages) == {"extra"}
    assert links["extra"][0] == "other (= 2.0-1)"
    candidate["packages"]["extra"] = [*packages["extra"], "notice"]
    candidate["links"].update(links)
    assert any("extra" in change for change in sources.differences(candidate, policy))
    with pytest.raises(ValueError, match="Incomplete package extra"):
        sources.installed(status.replace(b"hold ok installed", b"hold ok unpacked"))


def test_materials_require_exact_pairs_and_current_assets(reviewed, monkeypatch) -> None:
    policy, candidate = reviewed
    tag = "debian-trixie-files-fixture"
    required = policy["archive_required"]
    manifest = "".join(
        f"{name}\t{version}\t{name}.dsc\t1\t{sources.sha(pair.encode())}\t{tag}\n"
        for pair in required
        for name, version in [pair.split()]
    ).encode()
    policy["manifests"] = {tag: sources.sha(manifest)}
    py_tag, name, size, digest = policy["cpython"]
    assets = {
        tag: sorted(
            [
                ("source-files.tsv", len(manifest), "sha256:" + sources.sha(manifest)),
                *(
                    ("sha256-" + sources.sha(p.encode()), 1, "sha256:" + sources.sha(p.encode()))
                    for p in required
                ),
            ]
        ),
        py_tag: [(name, size, "sha256:" + digest)],
    }
    guide = "\n".join(policy["static_built_using"]).encode()
    policy["sqv_reference"] = ["guide", sources.sha(guide)]
    replies = {"guide": guide}
    for pair in policy["official"]:
        replies[pair] = pair.encode()
        policy["official"][pair] = [pair, sources.sha(replies[pair]), len(replies[pair])]

    def fetch(url, limit):
        return manifest if url.endswith("/source-files.tsv") else replies[url]

    monkeypatch.setattr(sources, "fetch", fetch)
    monkeypatch.setattr(sources, "release", assets.__getitem__)
    sources.check_materials(policy, candidate)
    reference = next(iter(policy["official"]))
    original = replies[reference]
    replies[reference] = b"x" * len(original)
    with pytest.raises(ValueError, match="Incorrect official source descriptor"):
        sources.check_materials(policy, candidate)
    replies[reference] = original

    with monkeypatch.context() as missing:
        missing.setattr(sources, "archived", lambda _: set(required) - {"gdbm 1.24-2"})
        with pytest.raises(ValueError, match="Missing archived materials.*gdbm 1.24-2"):
            sources.check_materials(policy, candidate)
    candidate["packages"]["libgdbm6t64"][3] = "1.24-3"
    with pytest.raises(ValueError, match="Unclassified sources"):
        sources.check_materials(policy, candidate)
    candidate["packages"]["libgdbm6t64"][3] = "1.24-2"
    replies["guide"] += b"x"
    with pytest.raises(ValueError, match="sqv source reference"):
        sources.check_materials(policy, candidate)
    replies["guide"] = guide
    assets[tag].pop()
    with pytest.raises(ValueError, match="Incorrect assets"):
        sources.check_materials(policy, candidate)
    manifest += b"x"
    with pytest.raises(ValueError, match="Incorrect manifest"):
        sources.check_materials(policy, candidate)

    manifest = manifest.removesuffix(b"x").replace(tag.encode(), b"unlisted-release")
    policy["manifests"][tag] = sources.sha(manifest)
    with pytest.raises(ValueError, match="Invalid material"):
        sources.check_materials(policy, candidate)


def test_recovery_binds_candidate_to_original_scan(reviewed, monkeypatch) -> None:
    policy, candidate = reviewed
    image_id = "sha256:" + "a" * 64
    info = {
        "Os": "linux",
        "Architecture": "amd64",
        "Id": image_id,
        "RootFS": {"Layers": candidate["layers"]},
        "Config": {"Labels": {"org.opencontainers.image.documentation": sources.GUIDE}},
    }

    def docker(*args):
        if args[0] == "image":
            return json.dumps([info]).encode()
        assert args[0] in ("create", "rm")
        if args[0] == "create":
            assert args[-1] == image_id
        return b"a" * 64

    def copy(container, path):
        if path.startswith(sources.LICENSES):
            return (ROOT / Path(path).name).read_bytes()
        return path.encode()

    def fingerprints(container, path):
        if path == "/usr/share/doc":
            return {f"{p}/copyright": r[-1] for p, r in candidate["packages"].items()}
        if path == sources.SITE:
            return {
                **{k: v for k, v in candidate["runtime"].items() if not k.startswith("/")},
                "news_bulletin_playlist-1.dist-info/licenses/LICENSE": sources.sha(
                    (ROOT / "LICENSE").read_bytes()
                ),
            }
        return {
            k.rsplit("/", 1)[-1]: v for k, v in candidate["runtime"].items() if "/lib-dynload/" in k
        }

    for path in policy["runtime"]:
        if path.startswith("/") and "/lib-dynload/" not in path:
            policy["runtime"][path] = sources.sha(path.encode())
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(sources, "docker", docker)
    monkeypatch.setattr(sources, "copy", copy)
    monkeypatch.setattr(sources, "fingerprints", fingerprints)
    monkeypatch.setattr(
        sources,
        "installed",
        lambda _: (
            {p: r[:4] for p, r in candidate["packages"].items()},
            candidate["links"],
            {p: p for p in candidate["packages"]},
        ),
    )
    monkeypatch.setattr(sources, "fetch", lambda *_: pytest.fail("Offline capture used network"))
    actual = sources.capture("stable-candidate", ROOT, policy, image_id)
    assert not sources.differences(actual, policy)
    for prefix, error in (
        ("babel-", "Missing babel LICENSE"),
        ("pillow-", "Missing pillow LICENSE"),
        ("PIL/", "Missing native files in PIL"),
        ("pillow.libs/", "Missing native files in pillow.libs"),
    ):
        with monkeypatch.context() as missing:
            missing.setattr(
                sources,
                "fingerprints",
                lambda c, path, prefix=prefix: {
                    k: v for k, v in fingerprints(c, path).items() if not k.startswith(prefix)
                },
            )
            with pytest.raises(ValueError, match=error):
                sources.capture("stable-candidate", ROOT, policy, image_id)
    candidate["packages"]["sqv"][0] = "1.3.0-3+b3"
    with pytest.raises(ValueError, match="Changed sqv identity"):
        sources.capture("stable-candidate", ROOT, policy, image_id)
    candidate["packages"]["sqv"][0] = policy["packages"]["sqv"][0]
    with pytest.raises(ValueError, match="scanned image"):
        sources.capture("stable-candidate", ROOT, policy, "sha256:" + "b" * 64)
    with monkeypatch.context() as empty:
        empty.setattr(
            sources, "copy", lambda c, path: b"" if path.endswith("/GPL-2") else copy(c, path)
        )
        with pytest.raises(ValueError, match="Empty file.*GPL-2"):
            sources.capture("stable-candidate", ROOT, policy, image_id)
    monkeypatch.setattr(sources, "copy", lambda *_: b"bad")
    with pytest.raises(ValueError, match="THIRD_PARTY_NOTICES"):
        sources.capture("stable-candidate", ROOT, policy, image_id)
