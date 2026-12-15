# News Bulletin Playlist

[English](README.md) · [Español](README.es.md)

**Automatically updated news bulletins on Spotify, powered by your own self-hosted service.**

[![MIT license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.15-blue)](pyproject.toml)
[![Development status](https://img.shields.io/badge/status-pre--release-orange)](docs/RELEASE_CHANNELS.md)

Keep up with the news without searching for each broadcaster's latest bulletin. One lightweight engine maintains multiple playlists across countries and languages, using shared source catalogues and configurable editorial and playback policies.

> **Experimental pre-release software.** The current development line is 0.3.0b1; Edge has been used in real operation, but stable acceptance is still pending. Features below describe integrated source code, not necessarily every published image. See the [release channels](docs/RELEASE_CHANNELS.md) and [current roadmap](https://github.com/eXPerience83/news-bulletin-playlist/issues/542).

## Listen now

You can listen to the project's public playlists without installing the application.

| Playlist | Description |
| --- | --- |
| [![Noticias España cover](assets/covers/spotify/spain_spanish_news.jpg)](https://open.spotify.com/playlist/5wmefECbXP18I6o4DCur2w) | [**Noticias España**](https://open.spotify.com/playlist/5wmefECbXP18I6o4DCur2w) — Spanish national news bulletins |
| [![Actualidad en profundidad cover](assets/covers/spotify/international_spanish_long_news.jpg)](https://open.spotify.com/playlist/0HrvxOBqYHSBwNpiZQeLOy) | [**Actualidad en profundidad · ES**](https://open.spotify.com/playlist/0HrvxOBqYHSBwNpiZQeLOy) — international news and analysis in Spanish |
| [![International News cover](assets/covers/spotify/international_english_news.jpg)](https://open.spotify.com/playlist/0lmtVEWVIgA8C0iobnohBh) | [**International News · EN**](https://open.spotify.com/playlist/0lmtVEWVIgA8C0iobnohBh) — concise international news in English |
| [![Wiadomości międzynarodowe cover](assets/covers/spotify/international_polish_news.jpg)](https://open.spotify.com/playlist/4ctM8CugEdvNVXjrDwNcDX) | [**Wiadomości międzynarodowe · PL**](https://open.spotify.com/playlist/4ctM8CugEdvNVXjrDwNcDX) — Polish-language international and world news |

Only confirmed public destinations are listed here. Update both language indexes together when a public destination changes. Cover images are bundled artwork, not a live preview of Spotify.

## Features

- One engine for multiple playlists, with shared source refreshes and independent destination reconciliation.
- Web administration for sources, playlists, owner templates, local drafts and cover artwork.
- Configurable episode duration, retention, capacity and source selection per playlist.
- Default chronological ordering or optional latest eligible bulletin per source first, followed by chronological history.
- Timezone-aware ordering based on edition evidence; no invented minute precision.
- Source JSON v1, individual playlist ZIP v3, playlist collection export and complete portable configuration export.
- Runtime status, diagnostics and sanitized read-only source audit exports.
- Responsive web interface, system/light/dark classic/dark green themes, and English/Spanish language selection (translation work is still in progress).
- Hardened non-root container, persistent local state, and no downloading or storing podcast audio.

## Web interface

The read-only status page is available at `/`. Protected administration is at `/admin/`.

<!-- Add reviewed real screenshots from a disposable fixture installation before this draft is merged. Do not use mock-ups or production credentials. -->

## Quick start

For a local source build with Docker Compose, clone this repository and run from its root:

```bash
docker compose up --build -d
docker compose ps
```

Open [http://127.0.0.1:8788/](http://127.0.0.1:8788/). This starts a local status/runtime host, not a configured Spotify service.

A fresh v11 installation contains no installed sources or active destinations. The bundled source presets and playlist examples are optional. To configure the service:

1. Set up protected administration and the Spotify application using the [deployment guide](docs/DEPLOY_TRUENAS.md) and [LAN authentication guide](docs/LAN_ADMIN_AUTH.md).
2. Explicitly import desired source presets or add supported sources.
3. Create a local playlist draft or convert a bundled example; set its sources and policies.
4. Connect Spotify and explicitly activate the playlist. Saving or importing a draft alone does not create a remote playlist.

For TrueNAS, use the [Custom App YAML](deploy/truenas.yaml) and [installation instructions](docs/DEPLOY_TRUENAS.md), not a Community catalog app.

**Upgrading an existing installation?** v11 is forward-only. Pre-v11 installations require the documented historical bridge; no older-image downgrade is supported after cutover. Read [portability](docs/PORTABILITY.md) and the [upgrade incident runbook](docs/V11_UPGRADE_INCIDENT_RUNBOOK.md) first. Portable configuration is not a full backup of /data, OAuth credentials, history, journals or remote destination bindings.

## Container channels

Package: [ghcr.io/experience83/news-bulletin-playlist](https://github.com/eXPerience83/news-bulletin-playlist/pkgs/container/news-bulletin-playlist).

| Channel | Purpose |
| --- | --- |
| dev | Explicitly published PR candidate |
| edge | Reviewed, integrated development builds; experimental |
| stable / latest | Exact stable release, only after explicit promotion |

The current publication target is AMD64. A merged PR or package version does not publish an image. Check [release channels](docs/RELEASE_CHANNELS.md) before selecting a tag; this table describes channel policy, not availability of a stable image.

## How it works

The engine detects possible changes, refreshes due source catalogues, persists official Spotify episode data, computes desired playlists locally and reconciles each destination safely. Shared catalogues are reused across playlists. The official Spotify Web API is the authority for episode metadata and playlist operations; incomplete catalogue evidence must not authorize destructive reconciliation.

See [architecture](docs/ARCHITECTURE.md), [source selection](docs/SOURCE_SELECTION.md) and [timezone and ordering](docs/TIMEZONES_AND_ORDERING.md).

## Spotify access and editorial independence

This project targets personal, non-commercial experimentation with Spotify Development Mode; access, authorized users and quota are subject to Spotify's requirements. The software license does not grant API access or commercial-use rights.

**Important:** the experimental automated change detector observes public Spotify show Embeds using an undocumented internal representation. Its use is not confirmed as permitted and may be inconsistent with Spotify's terms. Low request volume does not establish permission. The official Web API supplies authoritative episode data and performs playlist operations. Research into a supported alternative is tracked in [#297](https://github.com/eXPerience83/news-bulletin-playlist/issues/297).

Review Spotify's [quota modes](https://developer.spotify.com/documentation/web-api/concepts/quota-modes), [Developer Policy](https://developer.spotify.com/policy) and [Developer Terms](https://developer.spotify.com/terms) before operating the software. The project is not affiliated with or endorsed by Spotify or any news provider.

Playlist inclusion and ordering are independent of payments, sponsorship or donations. Paid placement and guaranteed inclusion are outside the product design.

## Security

Keep admin access and credentials on loopback or a trusted private network, or use the documented hardened HTTPS/reverse-proxy mode. Trusted-LAN HTTP is not encrypted; never expose backend port 8788 to the public Internet. Never commit passwords, tokens, private runtime data or real .env files. OAuth uses Authorization Code + PKCE. The container runs non-root with a read-only root filesystem, dropped capabilities and persistent /data.

## Documentation

| Guide | Purpose |
| --- | --- |
| [TrueNAS deployment](docs/DEPLOY_TRUENAS.md) | Install and configure |
| [LAN administration](docs/LAN_ADMIN_AUTH.md) | Protect admin access |
| [Portability](docs/PORTABILITY.md) | Import, export and migration |
| [Source catalogue](docs/SOURCE_CATALOG.md) | Bundled sources and selection |
| [Custom playlist templates](docs/CUSTOM_PLAYLIST_TEMPLATES.md) | Owner-defined playlists |
| [Cover artwork](docs/PLAYLIST_COVERS.md) | Artwork and attribution |
| [Diagnostics](docs/DIAGNOSTICS.md) | Operational evidence and troubleshooting |
| [Architecture](docs/ARCHITECTURE.md) | Engine and persistence contracts |
| [Release channels](docs/RELEASE_CHANNELS.md) | Publication and version policy |
| [Changelog](CHANGELOG.md) | Product and runtime changes |

## Development and roadmap

Development and CI use Python 3.15; the package also declares a Python 3.14 lower bound, which is not independently covered by current CI.

```bash
python3.15 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
ruff check .
ruff format --check .
mypy src
pytest
```

See [AGENTS.md](AGENTS.md) for repository engineering and review rules. Follow the [master roadmap #542](https://github.com/eXPerience83/news-bulletin-playlist/issues/542) for current priorities and [#565](https://github.com/eXPerience83/news-bulletin-playlist/issues/565) for stable acceptance. Historical implementation details are not a second roadmap.

## License

[MIT License](LICENSE) — Copyright (c) 2026 Roberto Ribes.

Spotify and third-party publisher names, logos, audio and metadata remain subject to their respective rights. The software license does not grant rights to third-party material.
