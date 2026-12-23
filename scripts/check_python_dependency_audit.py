"""Verify the exact public package inventory audited by Trivy in CI."""

from __future__ import annotations

import importlib.metadata
import json
import re
import sys
from pathlib import Path

REQUIRED = {"babel", "pillow", "pytest", "ruff", "mypy", "pyyaml"}
PROJECT = "news-bulletin-playlist"


def pair(name: object, version: object) -> tuple[str, str]:
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
        raise ValueError("Invalid package name")
    if not isinstance(version, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.+!_-]*", version):
        raise ValueError("Invalid package version")
    return re.sub(r"[-_.]+", "-", name).lower(), version


def inventory(items: list[tuple[str, str]]) -> set[tuple[str, str]]:
    names = {name for name, _ in items}
    if not names >= REQUIRED or PROJECT in names or len(names) != len(items):
        raise ValueError("Missing or duplicate package inventory")
    return set(items)


def snapshot() -> None:
    rows = json.load(sys.stdin)
    items = [pair(row["name"], row["version"]) for row in rows]
    if sum(name == PROJECT for name, _ in items) != 1:
        raise ValueError("Expected exactly one installed first-party package")
    selected = inventory([(name, version) for name, version in items if name != PROJECT])
    print("\n".join(f"{name}=={version}" for name, version in sorted(selected)))


def snapshot_installed() -> None:
    items = [
        pair(dist.metadata.get("Name"), dist.version) for dist in importlib.metadata.distributions()
    ]
    if sum(name == PROJECT for name, _ in items) != 1:
        raise ValueError("Expected exactly one installed first-party package")
    selected = inventory([(name, version) for name, version in items if name != PROJECT])
    print("\n".join(f"{name}=={version}" for name, version in sorted(selected)))


def report(requirements: Path, scan: Path) -> None:
    lines = requirements.read_text().splitlines()
    expected = inventory([pair(*line.split("==")) for line in lines])
    payload = json.loads(scan.read_text())
    results = payload["Results"]
    schema = payload["SchemaVersion"]
    if not isinstance(schema, int) or schema != 2:
        raise ValueError("Unexpected Trivy report schema")
    if not isinstance(results, list) or len(results) != 1:
        raise ValueError("Unexpected Trivy report schema")
    result = results[0]
    if result["Type"] != "pip" or Path(result["Target"]).name != "requirements.txt":
        raise ValueError("Wrong Trivy audit target")
    actual = inventory([pair(pkg["Name"], pkg["Version"]) for pkg in result["Packages"]])
    if expected != actual:
        raise ValueError("Trivy package/version coverage differs from the CI environment")

    findings = result.get("Vulnerabilities")
    if findings is None:
        findings = []
    if not isinstance(findings, list):
        raise ValueError("Invalid vulnerability findings")
    counts = {"HIGH": 0, "CRITICAL": 0}
    fixable = {"HIGH": 0, "CRITICAL": 0}
    for finding in findings:
        severity = finding["Severity"]
        if severity not in counts:
            raise ValueError("Unexpected severity in filtered report")
        if pair(finding["PkgName"], finding["InstalledVersion"]) not in actual:
            raise ValueError("Finding does not match an audited package version")
        fixed = finding.get("FixedVersion", "")
        if not isinstance(fixed, str):
            raise ValueError("Invalid fixed version")
        counts[severity] += 1
        fixable[severity] += bool(fixed)
    print("### CI Python dependency audit (baseline)")
    print(f"\nCoverage: {len(actual)} installed packages, exact names and versions.")
    for severity in counts:
        print(f"- {severity}: {counts[severity]} ({fixable[severity]} fixable)")


def main() -> None:
    if sys.argv[1:] == ["snapshot"]:
        snapshot()
    elif sys.argv[1:] == ["snapshot-installed"]:
        snapshot_installed()
    elif len(sys.argv) == 4 and sys.argv[1] == "report":
        report(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        raise SystemExit("Usage: snapshot | snapshot-installed | report REQUIREMENTS REPORT")


if __name__ == "__main__":
    main()
