from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/check_python_dependency_audit.py"
NAMES = ["Babel", "Pillow", "pytest", "ruff", "mypy", "PyYAML", "transitive"]


def test_snapshot_and_report_coverage(tmp_path: Path) -> None:
    packages = [{"name": name, "version": "1.2.3"} for name in NAMES]
    packages.append({"name": "news-bulletin-playlist", "version": "0.3.0b1"})
    snapshot = subprocess.run(
        [sys.executable, str(SCRIPT), "snapshot"],
        input=json.dumps(packages),
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "news-bulletin-playlist" not in snapshot
    assert "transitive==1.2.3" in snapshot
    requirements = tmp_path / "requirements.txt"
    requirements.write_text(snapshot)
    report = tmp_path / "report.json"
    payload = {
        "SchemaVersion": 2,
        "Results": [
            {
                "Target": "requirements.txt",
                "Type": "pip",
                "Packages": [{"Name": name, "Version": "1.2.3"} for name in NAMES],
                "Vulnerabilities": [
                    {
                        "PkgName": "Pillow",
                        "InstalledVersion": "1.2.3",
                        "Severity": "CRITICAL",
                        "FixedVersion": "1.2.4",
                    }
                ],
            }
        ],
    }
    report.write_text(json.dumps(payload))
    command = [sys.executable, str(SCRIPT), "report", str(requirements), str(report)]
    result = subprocess.run(command, capture_output=True, text=True, check=True)
    assert "CRITICAL: 1 (1 fixable)" in result.stdout
    for malformed in (True, False, 2.0, 0, 3, "2", None):
        payload["SchemaVersion"] = malformed
        report.write_text(json.dumps(payload))
        assert subprocess.run(command, capture_output=True, check=False).returncode != 0
    payload["SchemaVersion"] = 2
    findings = payload["Results"][0]["Vulnerabilities"]
    finding = findings[0]
    for malformed in (False, 0, [], {}, None):
        finding["FixedVersion"] = malformed
        report.write_text(json.dumps(payload))
        assert subprocess.run(command, capture_output=True, check=False).returncode != 0
    finding["FixedVersion"] = ""
    report.write_text(json.dumps(payload))
    result = subprocess.run(command, capture_output=True, text=True, check=True)
    assert "CRITICAL: 1 (0 fixable)" in result.stdout
    del finding["FixedVersion"]
    report.write_text(json.dumps(payload))
    result = subprocess.run(command, capture_output=True, text=True, check=True)
    assert "CRITICAL: 1 (0 fixable)" in result.stdout
    finding["FixedVersion"] = "1.2.4"
    for malformed in ({}, "", False, 0):
        payload["Results"][0]["Vulnerabilities"] = malformed
        report.write_text(json.dumps(payload))
        assert subprocess.run(command, capture_output=True, check=False).returncode != 0
    for clean in (None, []):
        payload["Results"][0]["Vulnerabilities"] = clean
        report.write_text(json.dumps(payload))
        result = subprocess.run(command, capture_output=True, text=True, check=True)
        assert "CRITICAL: 0 (0 fixable)" in result.stdout
    payload["Results"][0]["Vulnerabilities"] = findings
    payload["Results"][0]["Packages"].pop()
    report.write_text(json.dumps(payload))
    assert subprocess.run(command, capture_output=True, check=False).returncode != 0
    payload["Results"][0]["Packages"].append({"Name": "transitive", "Version": "1.2.3"})
    payload["Results"][0]["Packages"].append({"Name": "untracked", "Version": "1.2.3"})
    report.write_text(json.dumps(payload))
    assert subprocess.run(command, capture_output=True, check=False).returncode != 0
    payload["Results"][0]["Packages"].pop()
    findings[0]["InstalledVersion"] = "9.9.9"
    report.write_text(json.dumps(payload))
    assert subprocess.run(command, capture_output=True, check=False).returncode != 0
    findings[0]["InstalledVersion"] = "1.2.3"
    report.write_text(json.dumps(payload))
    subprocess.run(command, capture_output=True, check=True)


def test_snapshot_accepts_pip_when_installed(tmp_path: Path) -> None:
    packages = [{"name": name, "version": "1.2.3"} for name in NAMES + ["pip"]]
    packages.append({"name": "news-bulletin-playlist", "version": "0.3.0b1"})
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "snapshot"],
        input=json.dumps(packages),
        capture_output=True,
        text=True,
        check=True,
    )
    assert "pip==1.2.3" in result.stdout.splitlines()


def test_snapshot_rejects_missing_or_duplicate_distributions() -> None:
    base = [{"name": name, "version": "1.2.3"} for name in NAMES]
    project = {"name": "news-bulletin-playlist", "version": "0.3.0b1"}
    malformed = (
        base,
        base + [project, project],
        base + [project, {"name": "Babel", "version": "1.2.3"}],
        base + [project, {"name": "BABEL", "version": "1.2.3"}],
        base + [project, {"name": "bad/name", "version": "1.2.3"}],
        base + [project, {"name": "extra", "version": "not a version"}],
    )
    for packages in malformed:
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "snapshot"],
            input=json.dumps(packages),
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode != 0


def test_snapshot_installed_uses_current_interpreter_metadata() -> None:
    result = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "snapshot-installed"],
        capture_output=True,
        text=True,
        check=True,
    )
    rows = result.stdout.splitlines()
    assert [row.split("==", 1)[0] for row in rows] == sorted(row.split("==", 1)[0] for row in rows)
    assert "news-bulletin-playlist" not in result.stdout
    assert "babel==" in result.stdout
    assert "pytest==" in result.stdout
