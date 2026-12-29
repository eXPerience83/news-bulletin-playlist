"""Verify a preserved original Stable evidence ZIP against its version step log."""

import argparse
import hashlib
import re
import zipfile
from pathlib import Path


def verify(archive, log, *, run_id, attempt, artifact_id, revision, version):
    """Return original recovery inputs only after checking independently recorded IDs."""
    if attempt != 1 or min(run_id, artifact_id) < 1:
        raise ValueError("Expected first attempt and original positive IDs")
    if not re.fullmatch(r"[a-f0-9]{40}", revision) or not re.fullmatch(r"v\d+\.\d+\.\d+", version):
        raise ValueError("Invalid source revision or version")
    if not archive.is_file() or not log.is_file():
        raise ValueError("Original evidence unavailable or expired")
    matches = []
    for row in log.read_text(encoding="utf-8-sig").splitlines():
        # gh run view --log may prefix job and step names. The echoed printf is code.
        output = row.split("\t", 2)[-1].lstrip()
        output = re.sub(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z\s+", "", output)
        if re.match(r"^stable-evidence(?:\s|$)", output):
            matches.append(output.split()[1:])
    if len(matches) != 1 or len(matches[0]) != 8:
        raise ValueError("Expected exactly one original version receipt")
    run, number, asset, digest, source, image, recorded_version, published = matches[0]
    if (run, number, asset, source, recorded_version) != (
        str(run_id),
        str(attempt),
        str(artifact_id),
        revision,
        version,
    ):
        raise ValueError("Original run or revision mismatch")
    if not all(re.fullmatch(r"sha256:[a-f0-9]{64}", x) for x in (image, published)):
        raise ValueError("Invalid image or registry digest")
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError("Original artifact SHA-256 mismatch")
    with zipfile.ZipFile(archive) as z:
        expected = {
            "publication-image-id.txt",
            "publication-source-revision.txt",
            "publication-vulnerabilities.json",
            "publication-trivy-version.json",
        }
        if set(z.namelist()) != expected or len(z.namelist()) != len(expected):
            raise ValueError("Incomplete or ambiguous original artifact")
        for name, value in (
            ("publication-image-id.txt", image),
            ("publication-source-revision.txt", revision),
        ):
            if z.getinfo(name).file_size > 128 or z.read(name) != (value + "\n").encode():
                raise ValueError("Original image or revision differs")
    return image, published


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("log", type=Path)
    parser.add_argument("--run-id", type=int, required=True)
    parser.add_argument("--attempt", type=int, required=True)
    parser.add_argument("--artifact-id", type=int, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    try:
        image, digest = verify(**vars(args))
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        parser.error(str(exc))
    print(f"recover_image_id={image}\nrecover_digest={digest}")


if __name__ == "__main__":
    main()
