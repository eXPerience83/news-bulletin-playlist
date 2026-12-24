"""Validate the repository's uv version and Linux archive checksum pin."""

from __future__ import annotations

import os
import re
import sys
import tomllib
from pathlib import Path

PIN = re.compile(
    r'^required-version\s*=\s*"==(?P<version>[0-9]+\.[0-9]+\.[0-9]+)"'
    r"\s+# uv-sha256: (?P<sha256>[a-f0-9]{64})$",
    re.MULTILINE,
)


def read_pin(path: Path) -> tuple[str, str]:
    text = path.read_text(encoding="utf-8")
    marker = "# renovate: datasource=github-release-attachments depName=astral-sh/uv"
    if text.count(marker) != 1 or text.count("uv-sha256:") != 1:
        raise ValueError("Expected exactly one Renovate uv marker and checksum")
    matches = list(PIN.finditer(text))
    if len(matches) != 1:
        raise ValueError("Expected exactly one uv version/checksum pin")
    match = matches[0]
    document = tomllib.loads(text)
    uv = document.get("tool", {}).get("uv", {})
    version = match.group("version")
    if uv.get("required-version") != f"=={version}":
        raise ValueError("uv checksum is not associated with required-version")
    return version, match.group("sha256")


def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1] not in {"version", "checksum", "github-output"}:
        raise SystemExit("Usage: read_uv_pin.py version|checksum|github-output")
    version, checksum = read_pin(Path("pyproject.toml"))
    if sys.argv[1] == "version":
        print(version)
    elif sys.argv[1] == "checksum":
        print(checksum)
    else:
        output = os.environ.get("GITHUB_OUTPUT")
        if not output:
            raise SystemExit("GITHUB_OUTPUT is required")
        with Path(output).open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(f"sha256={checksum}\n")


if __name__ == "__main__":
    main()
