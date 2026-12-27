"""Validate the owner's Stable dispatch against a fresh snapshot of public Git refs."""

import os
import re
import subprocess
import tomllib

TAG = re.compile(r"(v|release-)(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True).strip()


def select_ref(refs: dict[str, str], version: str, recovery: bool) -> str:
    requested = TAG.fullmatch(version)
    if not requested or requested[1] != "v" or len(version) > 128:
        raise SystemExit("Expected an exact vMAJOR.MINOR.PATCH Docker tag")

    versions = {}
    for ref in refs:
        match = TAG.fullmatch(ref.removeprefix("refs/tags/"))
        if match and ref.startswith("refs/tags/"):
            number = tuple(map(int, match.groups()[1:]))
            if number in versions:
                raise SystemExit("Ambiguous stable version in both Git tag namespaces")
            versions[number] = ref

    number = tuple(map(int, requested.groups()[1:]))
    if not versions or number != max(versions):
        raise SystemExit("Requested version is missing or below the newest stable Git tag")
    ref = versions[number]
    if ref.startswith("refs/tags/v") and not recovery:
        raise SystemExit("Legacy Git tags are eligible only for recovery")
    return ref


def validate() -> None:
    version = os.environ["VERSION"]
    source = os.environ["SOURCE_SHA"]
    policy = os.environ["POLICY_SHA"]
    if not re.fullmatch(r"[0-9a-f]{40}", source) or policy != os.environ["GITHUB_SHA"]:
        raise SystemExit("Invalid source SHA or workflow revision")

    evidence = (os.environ["RECOVER_DIGEST"], os.environ["RECOVER_IMAGE_ID"])
    if any(evidence) and not all(re.fullmatch(r"sha256:[0-9a-f]{64}", item) for item in evidence):
        raise SystemExit("Recovery requires both the original digest and tested image ID")

    snapshot = git(
        "ls-remote", "--refs", "origin", "refs/heads/main", "refs/tags/v*", "refs/tags/release-*"
    )
    refs = {ref: oid for oid, ref in (line.split("\t") for line in snapshot.splitlines())}
    if refs.get("refs/heads/main") != policy:
        raise SystemExit("Main changed since dispatch")
    ref = select_ref(refs, version, all(evidence))
    local_object = git("show-ref", "--verify", "--hash", ref)
    commit = git("rev-parse", "--verify", ref + "^{commit}")
    if local_object != refs[ref] or commit != source:
        raise SystemExit("Git tag differs from the original ref or the approved commit")
    git("merge-base", "--is-ancestor", source, policy)

    package = tomllib.loads(git("show", source + ":pyproject.toml"))["project"]["version"]
    runtime = git("show", source + ":src/news_bulletin_playlist/__init__.py")
    if package != version[1:] or re.findall(r"^__version__\s*=.*$", runtime, re.M) != [
        f'__version__ = "{package}"'
    ]:
        raise SystemExit("Package or runtime version differs from the requested stable version")
    print(f"Validated {ref} at {source} for {version} against main {policy}")


if __name__ == "__main__":
    validate()
