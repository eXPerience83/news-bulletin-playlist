import hashlib
import zipfile

import pytest

from scripts.verify_stable_evidence import verify


def test_original_receipt_and_missing_evidence(tmp_path):
    archive = tmp_path / "original.zip"
    log = tmp_path / "version.log"
    image = "sha256:" + "a" * 64
    digest = "sha256:" + "b" * 64
    args = dict(run_id=15, attempt=1, artifact_id=27, revision="c" * 40, version="v1.2.3")
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("publication-image-id.txt", image + "\n")
        z.writestr("publication-source-revision.txt", args["revision"] + "\n")
        z.writestr("publication-vulnerabilities.json", "{}")
        z.writestr("publication-trivy-version.json", "{}")
    checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
    receipt = f"stable-evidence 15 1 27 {checksum} {args['revision']} {image} v1.2.3 {digest}"
    log.write_text("Verificación original\n" + receipt + "\n", encoding="utf-8")
    assert verify(archive, log, **args) == (image, digest)
    prefix = "publish\tPublish or reuse immutable version tag\t2026-12-28T13:07:49.519Z "
    log.write_text(
        prefix + "printf 'stable-evidence %s %s %s %s %s %s %s %s\\n'\n" + prefix + receipt,
        encoding="utf-8-sig",
    )
    assert verify(archive, log, **args) == (image, digest)
    for key, value in (
        ("run_id", 16),
        ("attempt", 2),
        ("artifact_id", 28),
        ("revision", "d" * 40),
        ("version", "v1.2.4"),
    ):
        with pytest.raises(ValueError):
            verify(archive, log, **{**args, key: value})
    for text in (
        "",
        receipt + "\n" + receipt,
        receipt.replace(image, digest),
        receipt + "\n" + prefix + "stable-evidence 15",
        "stable-evidence\n" + receipt,
        receipt + "\n2026-12-28T13:07:49Z stable-evidence broken",
    ):
        log.write_text(text)
        with pytest.raises(ValueError):
            verify(archive, log, **args)
    log.write_text(receipt)
    archive.write_bytes(b"changed")
    with pytest.raises(ValueError, match="SHA-256"):
        verify(archive, log, **args)
    archive.unlink()
    with pytest.raises(ValueError, match="expired"):
        verify(archive, log, **args)
