"""Compare the stopped candidate with reviewed Debian identities and delivery routes."""

import hashlib
import io
import json
import re
import subprocess
import sys
import tarfile
from pathlib import Path

GUIDE = "https://github.com/eXPerience83/news-bulletin-playlist/blob/main/docs/RELEASE_CHANNELS.md#container-sources-and-notices"
SOURCES = "eXPerience83/third-party-sources"
PYTHON = "/usr/local/lib/python3.15"
SITE = "/opt/venv/lib/python3.15/site-packages"
LICENSES = "/usr/share/licenses/news-bulletin-playlist"
EMPTY_LAYER = "sha256:5f70bf18a086007016e948b04aed3b82103a36bea41755b6cddfaf10ace3c6ef"
HEADER = (
    "binary_package\tbinary_version\tarchitecture\tsource_package\tsource_version"
    "\tbuilt_using\tstatic_built_using"
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def docker(*args):
    return subprocess.check_output(["docker", *args])


def copy(container, path):
    # Read a single file from a stopped container. Never extract paths to the host.
    with tarfile.open(fileobj=io.BytesIO(docker("cp", f"{container}:{path}", "-"))) as tar:
        (member,) = tar.getmembers()
        require(member.isfile() and member.name == Path(path).name, f"Invalid file {path}")
        return tar.extractfile(member).read()


def fingerprints(container, path):
    """Stream only the relevant paths. Keep aliases for Debian copyright files."""
    result = {}
    aliases = {}
    with subprocess.Popen(
        ["docker", "cp", f"{container}:{path}", "-"], stdout=subprocess.PIPE
    ) as proc:
        with tarfile.open(fileobj=proc.stdout, mode="r|*") as tar:
            for member in tar:
                name = member.name.removeprefix(Path(path).name + "/")
                if path == "/usr/share/doc":
                    if member.issym() and "/" not in name:
                        aliases[name] = member.linkname
                    if not re.fullmatch(r"[^/]+/copyright", name):
                        continue
                if path == SITE and not (
                    re.search(r"\.so(?:\.|$)", name) or ".dist-info/licenses/" in name
                ):
                    continue
                if member.isdir():
                    continue
                require(member.isfile() and name not in result, f"Unexpected path {name}")
                require(member.size > 0, f"Empty file {name}")
                result[name] = hashlib.file_digest(tar.extractfile(member), "sha256").hexdigest()
        # Drain the final tar padding before checking the exit code.
        proc.stdout.read()
        require(proc.wait() == 0, f"Cannot read {path}")
    for name, target in aliases.items():
        visited = {name}
        while target in aliases:
            require(target not in visited, f"Cyclic copyright alias {name}")
            visited.add(target)
            target = aliases[target]
        if target + "/copyright" in result:
            result[name + "/copyright"] = result[target + "/copyright"]
    return result


def installed(status):
    """Read the fields behind dpkg-query's binary and source projections."""
    packages = {}
    links = {}
    binary_names = {}
    for paragraph in status.decode().strip().split("\n\n"):
        fields = dict(re.findall(r"^([A-Za-z0-9-]+): (.*)$", paragraph, re.M))
        # A hold changes the selection, not the state of the installed files.
        _, error, state = fields["Status"].split()
        if state in ("not-installed", "config-files"):
            continue
        require(error == "ok" and state == "installed", f"Incomplete package {fields['Package']}")
        name, version, arch = (fields[key] for key in ("Package", "Version", "Architecture"))
        source, _, override = fields.get("Source", name).partition(" ")
        require(
            not override or re.fullmatch(r"\([0-9][A-Za-z0-9.+:~-]*\)", override),
            f"Invalid source override {name}",
        )
        source_version = override[1:-1] if override else version
        require(name not in packages and arch in ("amd64", "all"), f"Invalid package {name}")
        require(
            re.fullmatch(r"[a-z0-9][a-z0-9+.-]*", name)
            and re.fullmatch(r"[0-9][A-Za-z0-9.+:~-]*", version),
            f"Invalid binary {name}",
        )
        require(
            re.fullmatch(r"[a-z0-9][a-z0-9+.-]*", source)
            and re.fullmatch(r"[0-9][A-Za-z0-9.+:~-]*", source_version),
            f"Invalid source {name}",
        )
        packages[name] = [version, arch, source, source_version]
        # Match dpkg-query's ${binary:Package} for multiarch packages.
        binary_names[name] = f"{name}:{arch}" if fields.get("Multi-Arch") == "same" else name
        links[name] = [fields.get("Built-Using", ""), fields.get("Static-Built-Using", "")]
    require(packages, "Empty installed inventory")
    return packages, links, binary_names


def capture(image, root, policy, expected_id):
    (info,) = json.loads(docker("image", "inspect", image))
    require((info["Os"], info["Architecture"]) == ("linux", "amd64"), "Expected linux/amd64")
    require(
        info["Config"]["Labels"]["org.opencontainers.image.documentation"] == GUIDE,
        "Wrong source guide",
    )
    image_id = info["Id"]
    require(re.fullmatch("sha256:[0-9a-f]{64}", image_id), "Invalid image ID")
    require(
        expected_id is None or expected_id == image_id, "Candidate differs from the scanned image"
    )
    container = (
        docker("create", "--pull=never", "--entrypoint", "/bin/false", image_id).decode().strip()
    )
    require(re.fullmatch("[0-9a-f]{64}", container), "Invalid container ID")
    try:
        for name in ("THIRD_PARTY_NOTICES.txt", "LICENSE"):
            require(
                copy(container, f"{LICENSES}/{name}") == (root / name).read_bytes(),
                f"Changed {name}",
            )
        packages, links, binary_names = installed(copy(container, "/var/lib/dpkg/status"))
        notices = fingerprints(container, "/usr/share/doc")
        for name, row in packages.items():
            row.append(notices.get(name + "/copyright"))
        runtime = fingerprints(container, SITE)
        for directory in ("PIL", "pillow.libs"):
            require(
                any(key.startswith(directory + "/") for key in runtime),
                f"Missing native files in {directory}",
            )
        for package in ("babel", "pillow"):
            pattern = rf"{package}-[^/]+\.dist-info/licenses/LICENSE"
            require(
                any(re.fullmatch(pattern, key) for key in runtime), f"Missing {package} LICENSE"
            )
        app = [
            key
            for key in runtime
            if re.fullmatch(r"news_bulletin_playlist-[^/]+\.dist-info/licenses/LICENSE", key)
        ]
        require(
            len(app) == 1 and runtime[app[0]] == sha((root / "LICENSE").read_bytes()),
            "App license mismatch",
        )
        app_notice = (app[0], runtime.pop(app[0]))
        modules = PYTHON + "/lib-dynload"
        runtime.update(
            {f"{modules}/{key}": val for key, val in fingerprints(container, modules).items()}
        )
        for path in policy["runtime"]:
            if path.startswith("/") and not path.startswith(modules + "/"):
                content = copy(container, path)
                require(content, f"Empty file {path}")
                runtime[path] = sha(content)
    finally:
        docker("rm", "-v", container)
    require(runtime["/usr/bin/sqv"] == policy["runtime"]["/usr/bin/sqv"], "Changed sqv bytes")
    require(packages.get("sqv") == policy["packages"]["sqv"], "Changed sqv identity or notice")
    missing = [name for name, row in packages.items() if not row[-1]]
    require(not missing, f"Missing Debian copyright notices: {missing}")
    bases = re.findall(r"^FROM\s+(\S+)", Path("Dockerfile").read_text(), re.M | re.I)
    return dict(
        image_id=image_id,
        layers=info["RootFS"]["Layers"],
        bases=bases,
        packages=packages,
        binary_names=binary_names,
        notices=notices,
        links=links,
        runtime=runtime,
        app_notice=app_notice,
    )


def differences(candidate, policy):
    changes = []
    layers = candidate["layers"]
    base = policy["layers"]
    # BuildKit can append an empty WORKDIR layer after the copies and /data.
    if layers[-1:] == [EMPTY_LAYER]:
        layers = layers[:-1]
    if (
        candidate["bases"] != [policy["base"]] * 2
        or layers[: len(base)] != base
        or len(layers) != len(base) + 5
    ):
        changes.append("Base or inherited layers changed")
    for group in ("packages", "runtime"):
        expected, actual = policy[group], candidate[group]
        for key in sorted(expected.keys() | actual.keys()):
            if actual.get(key) != expected.get(key):
                before, after = expected.get(key), actual.get(key)
                if key not in expected or key not in actual:
                    action = "Added" if key not in expected else "Removed"
                    changes.append(f"{action} {group} {key}: {before} -> {after}")
                elif group == "packages":
                    fields = (
                        "binary version",
                        "architecture",
                        "source",
                        "source version",
                        "notice SHA-256",
                    )
                    for label, old, new in zip(fields, before, after, strict=True):
                        if old != new:
                            changes.append(f"{key} {label}: {old} -> {new}")
                else:
                    label = "license notice" if ".dist-info/licenses/" in key else "runtime file"
                    changes.append(f"Changed {label} {key}: {before} -> {after}")
    for name, fields in candidate["links"].items():
        for field, raw in zip(("built_using", "static_built_using"), fields, strict=True):
            expected = policy[field] if name == "sqv" else []
            actual = sorted(re.findall(r"([a-z0-9+.-]+) \(= ([^ )]+)\)", raw))
            if (
                ", ".join(f"{p} (= {v})" for p, v in actual) != ", ".join(sorted(raw.split(", ")))
                or [f"{p} {v}" for p, v in actual] != expected
            ):
                changes.append(f"Changed {name} {field}: {expected} -> {raw}")
    return changes


def check_digest_refresh(candidate, policy, previous):
    """Only the reference may move in a mechanical, same-tag refresh."""
    old = previous["base"]
    new = policy["base"]
    if old == new and candidate["bases"] == [old] * 2:
        return
    tag = old.split("@")[0]
    if new.split("@")[0] != tag or any(base.split("@")[0] != tag for base in candidate["bases"]):
        return
    require(re.fullmatch(r"[^@]+@sha256:[0-9a-f]{64}", new), "Expected a pinned Python digest")
    expected = {**previous, "base": new}
    require(policy == expected, "Python digest refresh also changed reviewed evidence")
    changes = differences(candidate, expected)
    require(not changes, f"Python digest refresh {old} -> {new} changed content: {changes}")
    print(f"Python digest refresh {old} -> {new}: reviewed content matches")


def write_inventory(out, candidate):
    """Preserve Container's evidence format and add the actual ordered layers."""
    out.mkdir(parents=True, exist_ok=True)
    records = candidate["packages"]
    rows = sorted(records.items())
    table = {
        "local-image-id.txt": [candidate["image_id"]],
        "source-revision.txt": [
            subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        ],
        "dockerfile-base-refs.txt": sorted(set(candidate["bases"])),
        "layers.txt": candidate["layers"],
        "binary-to-source.tsv": sorted(
            f"{candidate['binary_names'][name]}\t{v}\t{src}\t{sv}"
            for name, (v, _, src, sv, _) in rows
        ),
        "source-pairs.tsv": sorted({f"{src}\t{sv}" for _, (_, _, src, sv, _) in rows}),
        "native-obligation-evidence.tsv": [HEADER]
        + ["\t".join([name, *row[:4], *candidate["links"][name]]) for name, row in rows],
        "native-notice-sha256.txt": sorted(
            f"{h}  /usr/share/doc/{path}" for path, h in candidate["notices"].items()
        ),
        "inherited-runtime-sha256.txt": sorted(
            f"{h}  {path}" for path, h in candidate["runtime"].items() if path.startswith("/")
        ),
        "python-runtime-sha256.txt": sorted(
            f"{h}  {path}"
            for path, h in [*candidate["runtime"].items(), candidate["app_notice"]]
            if not path.startswith("/")
        ),
    }
    hashes = []
    for name, lines in table.items():
        data = ("\n".join(lines) + "\n").encode()
        (out / name).write_bytes(data)
        hashes.append(f"{sha(data)}  {name}\n")
    (out / "SHA256SUMS").write_text("".join(hashes))


def fetch(url, limit=1048576):
    return subprocess.check_output(
        ["curl", "-qfsSL", "--max-time", "30", "--max-filesize", str(limit), url]
    )


def release(tag):
    data = json.loads(fetch(f"https://api.github.com/repos/{SOURCES}/releases/tags/{tag}"))
    require(
        data["tag_name"] == tag and data["draft"] is False and data["prerelease"] is False,
        f"Invalid release {tag}",
    )
    return sorted(
        (a["name"], a["size"], a["digest"]) for a in data["assets"] if a["state"] == "uploaded"
    )


def archived(policy):
    pairs = set()
    assets = {tag: set() for tag in policy["manifests"]}
    for tag, digest in policy["manifests"].items():
        data = fetch(
            f"https://github.com/{SOURCES}/releases/download/{tag}/source-files.tsv", 65536
        )
        require(sha(data) == digest and data.endswith(b"\n"), f"Incorrect manifest {tag}")
        assets[tag].add(("source-files.tsv", len(data), "sha256:" + digest))
        for row in data.decode().splitlines():
            name, version, filename, size, checksum, locator = row.split("\t")
            require(
                locator in assets and filename and re.fullmatch("[0-9a-f]{64}", checksum),
                f"Invalid material {row}",
            )
            assets[locator].add(("sha256-" + checksum, int(size), "sha256:" + checksum))
            pairs.add(f"{name} {version}")
    for tag, expected in assets.items():
        require(sorted(expected) == release(tag), f"Incorrect assets {tag}")
    tag, name, size, digest = policy["cpython"]
    require(
        [a for a in release(tag) if a[0] == name] == [(name, size, "sha256:" + digest)],
        "Incorrect CPython source",
    )
    return pairs


def check_materials(policy, candidate):
    installed_pairs = {f"{src} {sv}" for _, _, src, sv, _ in candidate["packages"].values()}
    required = set(policy["archive_required"])
    notices = set(policy["notice_only"])
    official = set(policy["official"])
    require(
        not (notices & official or notices & required or official & required),
        "Ambiguous delivery routes",
    )
    routes = notices | official | required
    require(installed_pairs <= routes, f"Unclassified sources: {sorted(installed_pairs - routes)}")
    require((notices | official) <= installed_pairs, "Unused Debian decisions")
    require(
        required <= installed_pairs | set(policy["static_built_using"]),
        "Unrelated archive requirement",
    )
    missing = required - archived(policy)
    require(not missing, f"Missing archived materials: {sorted(missing)}")
    url, digest = policy["sqv_reference"]
    guide = fetch(url, 65536)
    require(sha(guide) == digest, "Incorrect sqv source reference")
    require(
        set(policy["static_built_using"]) <= set(guide.decode().splitlines()),
        "Incomplete sqv source reference",
    )
    for pair in sorted(official):
        url, digest, size = policy["official"][pair]
        data = fetch(url, 65536)
        require(
            len(data) == size and sha(data) == digest,
            f"Incorrect official source descriptor {pair}",
        )


def main():
    root = Path(__file__).resolve().parent
    policy = json.loads((root / "container-sources.json").read_text())
    require(len(sys.argv) >= 2, "Expected candidate image")
    image = sys.argv[1]
    publish = len(sys.argv) == 4 and sys.argv[2] == "publish"
    require(
        publish or len(sys.argv) == 2 or (len(sys.argv) in (4, 5) and sys.argv[2] == "inventory"),
        "Usage: IMAGE [publish IMAGE_ID | inventory OUT [REVIEWED_POLICY]]",
    )
    candidate = capture(image, Path.cwd(), policy, sys.argv[3] if publish else None)
    if len(sys.argv) >= 4 and not publish:
        write_inventory(Path(sys.argv[3]), candidate)
        if len(sys.argv) == 5:
            check_digest_refresh(candidate, policy, json.loads(Path(sys.argv[4]).read_text()))
    changes = differences(candidate, policy)
    for change in changes:
        print(change, file=sys.stderr)
    if publish:
        require(not changes, "Unreviewed candidate changes")
        check_materials(policy, candidate)
    print(f"Source inventory {candidate['image_id']}: {len(changes)} differences")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError, tarfile.TarError) as exc:
        raise SystemExit(f"Container sources: {exc}") from exc
