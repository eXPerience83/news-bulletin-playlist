from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/check_python_dependency_audit.py"
NAMES = ["Babel", "Pillow", "pytest", "ruff", "mypy", "PyYAML", "pip", "transitive"]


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
