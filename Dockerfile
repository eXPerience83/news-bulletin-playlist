# syntax=docker/dockerfile:1
FROM python:3.15.3-slim-trixie@sha256:614f36057c9e5cc2d5e0f537d9e6986170e27bc010d05aefe969ab3e11da9f5f AS builder

WORKDIR /build
COPY pyproject.toml README.md LICENSE ./
# Read the pin as data before running any code from the checkout.
RUN python -I - <<'PY'
import hashlib
import io
import pathlib
import platform
import re
import subprocess
import tarfile
import tomllib
import urllib.request

text = pathlib.Path("pyproject.toml").read_text(encoding="utf-8")
uv = tomllib.loads(text)["tool"]["uv"]
pins = re.findall(
    r'^required-version\s*=\s*"==([0-9]+\.[0-9]+\.[0-9]+)"\s+# uv-sha256: ([a-f0-9]{64})$',
    text, re.MULTILINE,
)
marker = "# renovate: datasource=github-release-attachments depName=astral-sh/uv"
if text.count(marker) != 1 or text.count("uv-sha256:") != 1 or len(pins) != 1:
    raise SystemExit("Expected one uv version and checksum pin")
version, expected = pins[0]
if (uv["required-version"] != f"=={version}" or uv["exclude-newer"] != "P3D"
        or uv["python-downloads"] != "never"):
    raise SystemExit("Invalid uv policy")
if platform.system() != "Linux" or platform.machine() != "x86_64":
    raise SystemExit("Expected Linux AMD64")
name = "uv-x86_64-unknown-linux-gnu"
url = f"https://github.com/astral-sh/uv/releases/download/{version}/{name}.tar.gz"
limit = 64 * 1024 * 1024
with urllib.request.urlopen(url, timeout=60) as response:
    archive = response.read(limit + 1)
if len(archive) > limit or hashlib.sha256(archive).hexdigest() != expected:
    raise SystemExit("uv archive checksum or size mismatch")
with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as source:
    member = source.getmember(f"{name}/uv")
    if not member.isfile():
        raise SystemExit("Expected a regular uv executable")
    data = source.extractfile(member).read()
    if not data.startswith(b"\x7fELF\x02\x01") or data[18:20] != b"\x3e\x00":
        raise SystemExit("Invalid uv architecture")
    binary = pathlib.Path("/tmp/uv")
    binary.write_bytes(data)
    binary.chmod(0o700)
actual = subprocess.check_output([binary, "--version"], text=True).split()
if actual[:2] != ["uv", version]:
    raise SystemExit("Unexpected uv version")
PY
COPY src ./src
# uv pip reads the project's P3D cutoff. Install a non-editable project in isolation.
RUN /tmp/uv venv --python /usr/local/bin/python /opt/venv \
    && /tmp/uv pip install --no-cache --python /opt/venv/bin/python . \
    && /tmp/uv pip check --python /opt/venv/bin/python \
    && chmod -R a+rX /opt/venv

FROM python:3.15.3-slim-trixie@sha256:614f36057c9e5cc2d5e0f537d9e6986170e27bc010d05aefe969ab3e11da9f5f AS runtime

ARG SOURCE_REVISION=dev

LABEL org.opencontainers.image.source="https://github.com/eXPerience83/news-bulletin-playlist" \
      org.opencontainers.image.description="News Bulletin Playlist. Sources and notices: https://github.com/eXPerience83/news-bulletin-playlist/blob/main/docs/RELEASE_CHANNELS.md#container-sources-and-notices" \
      org.opencontainers.image.documentation="https://github.com/eXPerience83/news-bulletin-playlist/blob/main/docs/RELEASE_CHANNELS.md#container-sources-and-notices" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.authors="Roberto Ribes"

ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    NEWS_PLAYLIST_DATA_DIR=/data \
    NEWS_PLAYLIST_BUILD_REVISION=${SOURCE_REVISION}

COPY --from=builder /opt/venv /opt/venv
COPY LICENSE /usr/share/licenses/news-bulletin-playlist/LICENSE
COPY THIRD_PARTY_NOTICES.txt /usr/share/licenses/news-bulletin-playlist/THIRD_PARTY_NOTICES.txt
COPY assets/covers/spotify /opt/news-bulletin-playlist/covers
RUN --network=none mkdir -p /data \
    && chown 10001:10001 /data

USER 10001:10001
WORKDIR /data

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --start-interval=1s --retries=3 \
    CMD ["news-playlist", "healthcheck"]

ENTRYPOINT ["news-playlist"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8080"]
