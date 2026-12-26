# News Bulletin Playlist

Service for dynamic news bulletin playlists across countries and languages,
with Spotify as the first destination.

> **Pre-release / active development (proposed 0.3.0b1 candidate; not published).** This is experimental software, not a finished multi-user playlist platform. Spotify's official Web API is the authority for episode catalogues and playlist operations; a separate, experimental public change detector is described below. The project is not affiliated with or endorsed by Spotify or any news provider.

> **Unreleased `main` — breaking forward-only v11 change:** a fresh installation starts with **zero** installed sources, playlist templates and Spotify destinations. The 13 bundled source and seven playlist examples are **not installed automatically**. Operators explicitly import sources from JSON and turn playlist examples into local drafts without Spotify/OAuth, then activate separately. Existing v6–v10 roots must first migrate using the documented bridge image; this version refuses pre-v11-only roots. `managed-state-v11.json` is the sole authority and `managed-state.json` remains inert evidence. **Downgrading to older images is not supported.** A full `/data` backup
would reduce irreversible-loss risk, but the owner has explicitly declined it
and a copy-based rehearsal for the planned cutover. An authorized first boot
**must** use `NEWS_PLAYLIST_STARTUP_INSPECTION=1` and confirm the original
four destinations, sources, detectors, policies and covers before release; the
release CLI rechecks all local inspection gates under lock. That cannot cancel
a prior old-container Spotify write. No production upgrade, GHCR image or
beta release is included in these development commits. See [the v11 installation contract](docs/architecture/installation-identity.md) and [portability details](docs/PORTABILITY.md).

Version **0.1.0** establishes the first supported persistence compatibility baseline: database
format 1 in `/data/news-bulletin-playlist-v1.sqlite3`. The private-development database at
`/data/news-bulletin-playlist.sqlite3` is not migrated into this baseline. From 0.1.0 forward,
persistence changes require explicit reviewed forward migrations from database format 1.
The current database format is **3**: format 2 adds separate accepted-episode research history and
format 3 widens episode/history provenance for validated public release timestamps. Startup applies
those reviewed forward migrations in place; the filename is unchanged.

## Goal

Run **one engine that can maintain multiple news-bulletin playlists** from shared provider data.

Spanish-language news is the first implementation and validation target. The architecture is intentionally multi-playlist, multi-country and multi-language so the same runtime can power English, French, German, Polish and additional playlists without duplicating the application.

Core architectural invariant:

> **Detect changes -> refresh only what is due -> persist Spotify episodes -> compute locally -> reconcile safely.**

A source is independent from a playlist and may feed several playlists. Public Spotify observation is used only to decide whether a source catalogue needs refreshing. The official Spotify Web API show catalogue supplies episode IDs, URIs and metadata; unchanged sources reuse durable local state, then every configured destination playlist is evaluated and reconciled independently.

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the architectural contract and invariants. Notable product/runtime changes are tracked in [`CHANGELOG.md`](CHANGELOG.md). For the unreleased forward-only v11 candidate, consult [the 0.3.0b1 acceptance plan](docs/BETA_V11_ACCEPTANCE.md); the [0.2.3b1 recovery plan](docs/BETA_TRUENAS_RECOVERY.md) is historical only.

## What works today — and what does not

- **Available on existing migrated installations:** manage preserved historical templates and real destinations, including source assignments and duration limits. On fresh v11 installations, bundled examples are not operational templates until selected explicitly.
- **Available:** add supported Spotify **shows/sources** through Admin and assign them to managed playlists.
- **Available in integrated `main`:** create, edit, hide and delete installation-owned **playlist drafts** in Admin, with deliberate Spotify activation and independent metadata/cover sync. Saving a draft does not create a Spotify playlist.
- **Available in integrated `main`:** export/import source definitions using portable JSON v1 (with preview and conflict resolution) and export/import playlist bundles as self-contained ZIP v2, importing them as editable drafts. These portable formats **are not a backup** of Spotify destinations, OAuth credentials, SQLite history or production data. See [portability documentation](docs/PORTABILITY.md).
- **Available:** use **Admin → Sources → Export all audits** to run a read-only background audit with progress, cancellation and a sanitized per-source ZIP, without blocking the other Admin pages. See [the Source Audit export guide](docs/DIAGNOSTICS.md#export-all-source-audits-read-only).
- **Integrated into unreleased `main` (#552):** fresh empty-default v11, authenticated source JSON preset import, seven read-only playlist examples and explicit conversion to durable editable drafts; no OAuth or provider call for local preparation. #553 synthetic migration/import acceptance has passed; real TrueNAS/Spotify acceptance still requires explicit operator authorization. More international sources and editorial filtering remain separate work.
- **Deployment scope:** experimental, self-hosted operation; protect Admin and credentials on a trusted LAN or through the supported hardened HTTPS/reverse-proxy configuration. Publishing the source under MIT does not grant expanded Spotify API access.

## Playlists

The currently public production playlists are:

### Spain

- [**Noticias España**](https://open.spotify.com/playlist/5wmefECbXP18I6o4DCur2w) — selected Spanish news bulletins, automatically updated and ordered newest first.

### International

- [**Actualidad en profundidad · ES**](https://open.spotify.com/playlist/0HrvxOBqYHSBwNpiZQeLOy) — noticias y análisis internacionales en español de 10 a 35 minutos, procedentes de DW y N+ Univision.
- [**International News · EN**](https://open.spotify.com/playlist/0lmtVEWVIgA8C0iobnohBh) — concise international news bulletins in English.
- [**Wiadomości międzynarodowe · PL**](https://open.spotify.com/playlist/4ctM8CugEdvNVXjrDwNcDX) — international and Poland/world news bulletins in Polish.

Only confirmed public production destinations belong in this index. Built-in templates, private
playlists and test destinations are not listed merely because they exist. Whenever a public playlist
is added, removed, renamed or replaced, update this section in the same change so the README remains
the stable public discovery point.

Initial product defaults:

- keep episodes published within the last **48 hours** by default; a separate curated long-form template uses 96 hours to span weekends;
- cap a playlist at **100 episodes**;
- order by parsed semantic edition timestamp (`edition_at`) when available; otherwise preserve explicit Spotify release-date/first-seen provenance without inventing minute precision;
- make the minimum and maximum episode duration a **per-managed-playlist setting** editable from `/admin/`;
- keep the provisional default at **0..30 minutes / 0..1800 seconds** for existing concise templates; the optional long-form template has a reviewed **10..35-minute** range;
- prefer bulletin sources whose normal publishing format is concise; a source that is predominantly long-form is not promoted merely because individual episodes might fit under 30 minutes;
- retain operational metadata locally for **30 days**;
- run the production engine approximately every **10 minutes**;
- never download or store podcast audio;
- use Spotify episode ID/URI as canonical runtime identity and the official show catalogue as episode authority;
- allow playlist-specific policies to override defaults when required.

The 30-minute ceiling remains provisional for **currently active concise playlists**; the
completed #132 duration research recommended a future concise range of 0..21 minutes without
changing existing destinations. Sanitized diagnostics continue to record duration exclusions,
accepted editions of at least 20 minutes and per-source/per-playlist duration histograms.

The built-in [**Actualidad en profundidad · ES**](https://open.spotify.com/playlist/0HrvxOBqYHSBwNpiZQeLOy)
(`international_spanish_long_news`, #509) was publicly activated and validated on
**2026-10-13** after a controlled TrueNAS deployment and Spotify metadata/cover sync.
It curates international Spanish-language news analysis from DW Actualidad en análisis
and N+ Univision 24-7, with an inclusive **600..2100-second (10..35 minute)** range,
**96-hour** retention and the existing 100-episode cap. These sources do not change
any concise playlist assignment. Four-day retention helps bridge weekday/weekend gaps,
but does **not** guarantee a minimum number of playable episodes. The deployment's
initial four entries expanded to five in verified subsequent cycles without repeated
unnecessary playlist writes; ongoing freshness/coverage remains subject to monitoring.

Hoy en EL PAÍS is **not** included: the previously reviewed source audit observed a null
catalogue slot and unproven coverage. Such a source must not authorize **full replacement**
until a clean refresh proves coverage. The add-only fallback can use positively observed,
eligible episodes without inferring removals, subject to destination capacity and
readback safeguards; this is not a claim that Hoy en EL PAÍS was enabled.

Admin exposes both bounds in whole minutes. Eligibility uses the inclusive range
`min_duration_seconds <= duration_seconds <= max_duration_seconds`; unknown duration remains
excluded. Existing exact-second bounds survive Save when their displayed minutes are unchanged;
changing a minute value stores exactly `minutes * 60`. New choices are limited to 24 hours,
while historical over-cap values remain loadable and can round-trip unchanged. Maximum exceptions
raise only the upper bound and never bypass the minimum. Save is local and wakes normal item
reconciliation; Spotify metadata/cover synchronization remains a separate action.

Activation snapshots both duration bounds and nullable ordering in provisioning journal v4;
pending v1–v3 journals remain readable for recovery (v1 defaults the minimum to 0).
The current managed-state document supports schema v10 for portable imports,
custom drafts and installed source definitions while retaining reviewed legacy upgrade paths.
SQLite remains database format 3 for episode/history state; the partial-addition
fallback has a separate durable intent fence. Duration eligibility remains per playlist
over the shared persisted catalogue.

## Editorial independence

Playlist inclusion and ordering are based on source/editorial rules, freshness and playlist policy — **never on payment, donations, sponsorship or other compensation**.

Paid playlist placement, guaranteed inclusion, paid priority and sponsor-funded changes to playlist content are explicitly outside the product design.

Possible future monetization of the software or a separate qualifying non-streaming service is a different concern and must remain separate from playlist composition.

## Spotify access model and compatibility notice

The application currently targets personal, non-commercial experimentation with Spotify's
**Development Mode**, not unrestricted public use of Spotify's API. Spotify's current
[quota-mode documentation](https://developer.spotify.com/documentation/web-api/concepts/quota-modes)
requires the developer-account owner to have Spotify Premium and limits the number of authorized
test users; access and quota conditions can change. Releasing this code publicly does not provide
API authorization, extra quota, or a commercial-use license from Spotify.

**Important — experimental automated public-page access:** approximately every ten minutes, the
engine observes configured **Spotify show Embeds** to check for a possible new episode. It extracts
the newest episode identity from an internal `__NEXT_DATA__` representation that Spotify does not
document as a supported change-detection API. This is a bounded change signal, not a substitute
for an official episode catalogue: the application retrieves authoritative episode data and performs
playlist reads/writes through the authenticated Spotify Web API; it never downloads podcast audio.
Nevertheless, this automated use of an undocumented public interface **may be inconsistent with
Spotify's terms and is not confirmed as permitted**. Low request volume, avoiding full-catalogue
scraping and publishing a warning do **not** themselves establish permission.

The current detector remains in the experimental implementation pending a tested lower-quota,
officially supported alternative. [Issue #297](https://github.com/eXPerience83/news-bulletin-playlist/issues/297)
tracks that non-blocking research. Anyone operating or distributing the software is responsible
for reviewing applicable [Spotify Developer Policy](https://developer.spotify.com/policy),
[Developer Terms](https://developer.spotify.com/terms) and service rules independently.
This repository does not claim Spotify approval or guaranteed future compatibility.

See [`docs/P0_FINDINGS.md`](docs/P0_FINDINGS.md) for historical Spotify research and
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the current runtime contract.

## Initial providers

The runtime catalog is intentionally stricter than the research list: a source needs one deterministic Spotify show identity, suitable title/filter rules and a bulletin-like publishing format suitable for the playlist.

Source research and the admin UI classify each product on three independent axes:

> **`ORIGIN · SCOPE · LANGUAGE`**

`ORIGIN` is the provider's country or institution, independently of editorial coverage and language; no country is invented for an institution. `SCOPE` is `LOC`, `REG`, `NAT`, `INT` or `MIX`. **CNN 5 Cosas is `US · INT · es-ES`**, so its US origin does not make it US-local; it is the current default only for the international Spain-Spanish product, not the Spain-national playlist. See [`docs/SOURCE_SELECTION.md`](docs/SOURCE_SELECTION.md).

| Provider | Classification | Duration profile | Typical format |
| --- | --- | --- | --- |
| Cadena SER | `ES · NAT · es-ES` | Mixed | hourly bulletins, with a longer morning edition |
| RNE | `ES · NAT · es-ES` | Concise | recurring radio bulletins |
| Onda Cero | `ES · NAT · es-ES` | Concise | recurring radio bulletins |
| ABC — Las Noticias de ABC | `ES · NAT · es-ES` | Concise | concise daily news editions |
| CNN 5 Cosas | `US · INT · es-ES` | Concise | concise international briefing; default for `INT · es-ES` |
| UN News Today | `UN · INT · en` | Concise | daily concise global bulletin |
| Reuters — World News | `GB · INT · en` | Concise | daily global English briefing; default alongside UN News Today for `INT · EN` |
| United Nations — ONU en minutos | `UN · INT · es` | Concise | filtered global Spanish bulletin; spoken locale still unresolved |
| N+ Univision 24-7 | `US · INT · es` | Concise | daily international/US Spanish newscast; spoken locale still unresolved |
| DW — Actualidad en análisis | `DE · INT · es` | Mixed | international Spanish analysis with occasional >30-minute editions filtered by destination policy |
| RFI — Journal Monde | `FR · INT · fr` | Concise selected product | dedicated parser/filter admits only Journal Monde editions from the mixed Spotify product |
| Deutschlandfunk — Die Nachrichten | `DE · MIX · de` | Concise | recurring short Germany/world bulletins |
| RMF FM — Fakty | `PL · MIX · pl` | Mixed | recurring short Poland/world bulletins, with occasional longer editions |

Regional Spanish products such as **RFI Español — Noticias de América** remain research candidates rather than default runtime sources because Latin-American/Americas-focused news is kept separate from Spain-focused and world-Spanish products. Predominantly long-form products such as **BBC Global News Podcast** are likewise not promoted to the runtime catalog under the current concise-source rule.

See [`docs/P0_FINDINGS.md`](docs/P0_FINDINGS.md), [`docs/SOURCE_CATALOG.md`](docs/SOURCE_CATALOG.md), [`docs/SOURCE_SELECTION.md`](docs/SOURCE_SELECTION.md) and issue #53 for continuing source research.

## Container runtime

For GHCR downloads, see [container sources and notices by image digest](https://github.com/eXPerience83/news-bulletin-playlist/blob/main/docs/RELEASE_CHANNELS.md#container-sources-and-notices).

The supported runtime is a hardened Python 3.15 container. One long-lived process owns the HTTP status/admin surface and one sequential engine scheduler; it does **not** create one cron, worker or container per playlist.

The container uses a read-only root filesystem, runs as a non-root numeric UID/GID, keeps `/data` as its only persistent writable path and drops Linux capabilities. `/healthz` validates persistent storage. The read-only `/` page reports runtime/Spotify state plus last cycle, next run, source outcomes and playlist outcomes when the engine is configured.

For local Docker:

```bash
docker compose up --build -d
docker compose ps
```

The local status page is available only on `http://127.0.0.1:8788/`.

The base container remains healthy without active managed playlists and reports **Not configured**. On a **fresh v11** root, the bundled sources and playlist examples are read-only: use protected `/admin/` to explicitly import selected source preset JSON, then turn an eligible playlist example into a local editable draft (or create your own). Neither action requires Spotify OAuth. A separate, deliberate activation with Spotify connected creates the public destination; its initial request includes attribution, followed by a best-effort selected-cover upload **after durable provisioning**. Subsequent changes to public metadata or cover use **Apply Spotify metadata & cover** explicitly. Existing v6–v10 installations require the [bridge migration](docs/PORTABILITY.md) before running this version. See [`docs/DEPLOY_TRUENAS.md`](docs/DEPLOY_TRUENAS.md) and the [v11 beta acceptance plan](docs/BETA_V11_ACCEPTANCE.md) before any live upgrade.

For TrueNAS 26-BETA.3 or newer, create a dedicated dataset with the **Apps** preset and install [`deploy/truenas.yaml`](deploy/truenas.yaml) as a **Custom App via YAML**, not as a Community catalog app. The base YAML publishes the read-only status UI on port `8788` and contains no Spotify credentials.

Production `/admin/` and the Spotify callback are intentionally fail-closed. When an external HTTPS origin is configured, administration is accepted only from the explicitly configured immediate reverse-proxy IP/CIDR and only when that proxy asserts `X-Forwarded-Proto: https`. Direct HTTP access to the backend cannot reach the first-party `/admin/login` form in that mode. Successful login creates a server-side session with a session cookie. Loopback HTTP remains available only for local/P0 development.

## Development

Development and GitHub CI target **Python 3.15**; see the [CI workflow](.github/workflows/ci.yml) and applicable workflows for the selected versions. [Package metadata](pyproject.toml) also permits Python 3.14, but current CI is not a Python 3.14 compatibility run. uv's exact version, Linux GNU amd64 archive SHA-256 and 72-hour resolution cutoff live in `pyproject.toml`; Renovate updates the version and checksum together. The checksum is for the compressed Linux archive only. Windows uses the official Windows distribution and checks the same pinned uv version.

```bash
uv venv --python "$(command -v python3.15)" .venv
uv pip install --python .venv/bin/python -e '.[dev]'
.venv/bin/python -m pytest
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/python -m mypy src
```

Install the official uv distribution at the version required by the repository before running
these commands. Recreate an environment that was previously populated with pip by removing only
this repository's `.venv` and running the commands above again. uv does not automatically remove
unmanaged packages from an existing environment. The `coverage` and `cover-renderer` dependency
groups are installed only by their corresponding workflows. Resolution uses the repository's
72-hour `exclude-newer` setting. There is no committed lockfile in this phase, so the allowed
mature versions may still resolve differently on later installations.
For changes to the coverage group or shared uv configuration, validate the affected
coverage audit (#564) deliberately; its PR filter only watches its workflow file.
For renderer changes follow [the cover validation procedure](docs/PLAYLIST_COVERS.md).
When updating pinned Actions, review the new immutable revision and update the
corresponding contract assertions in the same PR.

Before creating or updating a PR, developers and Codex can apply all Ruff lint fixes and formatting with one cross-platform command from the repository root. Activate the development environment first (`source .venv/bin/activate` on POSIX or `.\.venv\Scripts\Activate.ps1` in PowerShell) so the helper can find Ruff on PATH:

```bash
python scripts/ruff_fix.py
```

That helper runs `ruff check --fix .` followed by `ruff format .`; Ruff remains the single source of truth and no additional formatting tool or pre-commit dependency is required.

CI runs `ruff check .`, `ruff format --check .`, mypy and pytest on **Python 3.15 only**. Ruff and mypy deliberately retain the Python 3.14 grammar/type minimum. The [Dockerfile](Dockerfile) at the reviewed revision defines the pinned Python base image tag and digest. Identifying the deployed runtime requires independent evidence of the actual running application image and its digest; do not infer it from `main`. CI does not directly retest Python 3.14. A separate Container workflow validates the candidate Docker/Compose build. Edge publication is deliberate: **Publish edge AMD64** is manually dispatched from the current `main`, builds and smoke-tests that exact revision, and only after success promotes its immutable `sha-<full-main-sha>` digest to `edge` / `edge-amd64` in GHCR.

## Domain and configuration contract

Normal operation separates immutable application examples from installation-owned configuration. On **unreleased v11** the authoritative document is `/data/managed-state-v11.json`. A genuinely fresh installation has no installed sources, templates or destinations: built-in source/playlist examples must be selected explicitly and never create Spotify resources on load. The historical bridge migration from v6–v10 preserves installed definitions, Spotify destination IDs, assignments and local policies. Automatic conversion is no longer supported in current startup. The old `managed-state.json` stays inert; it is **not** a fallback or rollback store. Missing or corrupt v11 state fails closed. There is **no supported downgrade** to a pre-v11 image. Canonical Spotify show identities deduplicate source imports; OAuth secrets and provider history are stored separately from this managed configuration.

Portable playlist JSON/ZIP exports are available for eligible managed-playlist and local-draft Admin cards. Existing objects may require explicit preparation of a portable UUID before export. ZIP includes exact playlist policies, selected sources and its verified JPEG, and can be previewed/imported as a **local draft** with conflict checking and idempotence. Fresh v11 installs can explicitly install source JSON examples and convert playlist examples to drafts without Spotify/OAuth; imports and draft creation do **not** implicitly activate a Spotify destination. Historic v9/v10 preparation and ZIP adoption rules are described in [the portability guide](docs/PORTABILITY.md), but do not authorize reverting v11. Neither source JSON nor playlist ZIP backs up OAuth, SQLite, journals, real Spotify destination identities or the complete `/data` dataset.

The Add Source flow accepts only a canonical 22-character show ID, `spotify:show:<id>`, or `https://open.spotify.com/show/<id>` (optionally with one `si` share parameter). It extracts the ID locally, then uses known Spotify API endpoints for bounded validation; it never fetches the pasted URL. Inspection remains transient and Create performs fresh validation before saving only the canonical source definition. Safe metadata editing, reversible enable/disable, playlist assignment, and explicit deletion of unreferenced custom sources are available.

The managed state is compiled from the persisted installation-owned catalog into the same `EngineConfig` used by the production engine. On new forward-only v11 migrations, all historical sources—including former image presets and manually installed stations—are saved in the ordered owner inventory, not duplicated in the managed overlay. The legacy origin is retained only for audit evidence. New source creation and source JSON/ZIP imports update that inventory via validated transactions. Ordinary administration happens through `/admin/`: owner sources can be edited, disabled, or deleted only when unreferenced. Bundled examples remain read-only until explicitly installed. A disabled custom source remains assigned durably as an inactive assignment, but contributes no episodes. At the next normal reconciliation its episodes may be removed while the playlist keeps updating from its remaining enabled sources. Re-enabling restores the assignment automatically; explicit unassignment removes it permanently. Active playlists must retain at least one enabled assigned source, including during pending activation. Provider failures remain fail-closed and do not exclude enabled assignments. A source selected by several active playlists is refreshed at most once when a detector change, inactivity audit or explicit stale-item escalation makes that catalogue due; unchanged source state is reused locally. Duration-only changes are local playlist policy and do not require a Spotify reconnect or metadata write.

When upgrading from the earlier freeze-on-disable contract, the safe normalization pauses active playlists whose assigned sources are all disabled. This changes only the local playlist's `enabled` flag: assignments and Spotify destination IDs remain unchanged, with no provider I/O. New v11 authority remains subject to CAS and fail-closed validation. Admin remains available to enable an assigned source, select another enabled source or keep the playlist paused. Activation after repair is explicit and requires at least one enabled assigned source.

On unreleased v11, runtime/Admin edits and source/playlist imports compile solely against the frozen **installation-owned** `/data/managed-state-v11.json` authority; legacy `managed-state.json` remains readable only as inert migration evidence. Unreferenced bundled examples do not enter the effective configuration. The earlier full-YAML runtime route is retired. A non-empty obsolete `NEWS_PLAYLIST_CONFIG` value or leftover `/data/news-bulletin-playlist.yaml` causes fail-closed startup; the app does not rewrite or delete legacy files automatically.

The current built-in runtime source IDs are `ser`, `rne`, `ondacero`, `abc`, `cnn`, `un_news_en`, `reuters_world`, `nplus_univision`, `dw_actualidad`, `un_news_es`, `rfi_fr`, `dlf_news` and `rmf_fakty`. Research candidates remain outside ordinary selectable production configuration until their Spotify show identity, catalogue behavior, parser/filter contract, editorial scope and typical episode duration have been checked.

Spotify episode ID/URI is the canonical runtime episode identity. Titles, release-date metadata, parsed `edition_at`, first-seen timestamps and timestamp provenance are metadata, never an alternative identity. Spotify show references identify read-only source catalogues and remain distinct from writable playlist destinations.

A cycle builds desired playlists from durable Spotify-first episode state. Therefore a detector/catalogue failure does not erase still-valid recent episodes; they age out naturally at the playlist retention boundary. Normal detector changes refresh only the changed source. Inactivity audits are configurable and exceptional stale/unavailable-item evidence may refresh other relevant catalogues. Destination failures are isolated so one Spotify playlist cannot block another, and unsafe/ambiguous outcomes preserve the existing destination rather than treating missing evidence as authoritative emptiness.

Spotify playlist descriptions are plain text from the Web API contract. Managed descriptions stay attribution-free locally; **new playlist creation already includes the attribution in its initial request** and later explicit metadata sync renders `<base> · Made with News Bulletin Playlist · by eXPerience83 · https://github.com/eXPerience83/news-bulletin-playlist` (or the same footer without the initial ` · ` with an empty base), bounded to 300 characters. The footer reserves 110 characters, leaving 190 for the base at metadata sync. Local descriptions up to the existing 248-character limit remain loadable and saveable without truncation; an overlong explicit sync fails before the metadata PUT with instructions to shorten the base, while cover upload remains independent. CR/LF in the base is converted to spaces only in the remote description. Whether a Spotify client renders that URL as clickable is client behavior and is not assumed by the application.

## License and copyright

The project software is released under the **MIT License**; see [`LICENSE`](LICENSE).

Copyright (c) 2026 Roberto Ribes.

The MIT notice must remain in copies or substantial portions of the software. The official
application also displays its author and generator credit. MIT does not require independent
forks to preserve a visible attribution in Spotify playlist descriptions.

Spotify, publishers' names, logos, audio, metadata and other third-party intellectual property
remain subject to their respective owners' rights; the software license does not grant rights to
those external materials. Curated bundled cover assets need a separate provenance/rights check
before the repository is made public.

## Security

Do not commit Spotify client secrets, refresh tokens, `.env` files, administration passwords or the runtime database. Production Spotify authorization uses Authorization Code + PKCE and does not require a Spotify Client Secret. The durable refresh credential is stored owner-only under `/data`; access tokens remain memory-only.

The current TrueNAS production choice is explicit trusted-LAN administration: set `NEWS_PLAYLIST_ADMIN_MODE=lan`, keep backend port `8788` private to the trusted LAN, and do not configure `NEWS_PLAYLIST_EXTERNAL_URL` or `NEWS_PLAYLIST_TRUSTED_PROXY_CIDRS`. Operators sign in at `/admin/login`; the server then authenticates requests using a server-side session and session cookie. In LAN mode, credentials and session traffic travel over HTTP without TLS, so port `8788` must stay exclusively on a trusted private network. Never forward it from the router, expose it through a public tunnel/funnel, or use it on an untrusted network. The hardened HTTPS/reverse-proxy mode remains implemented as another supported deployment option tracked by #145. Runtime OAuth operations and scheduler token refreshes are serialized so reconnect/refresh cannot race against the same credential store.

## Roadmap

Version **0.1.0** remains the first supported persistence compatibility baseline. The current
pre-release line is **0.2.x**; `1.0.0` remains a later product milestone for a sufficiently mature
administration experience rather than a persistence-format milestone.

### Current work

1. **Managed catalog validation** — operate Spain-focused Spanish plus the initial international
   playlists from the same TrueNAS instance, review sanitized diagnostics and refine source/policy
   choices from real operation.
2. **Administration maturity** — continue toward a UI that can manage playlists and supported
   Spotify-first sources without restoring a second runtime configuration path.
3. **Source/catalog expansion** — add more concise, deterministic sources and playlist definitions
   without duplicating the engine.
4. **Public release readiness** — complete the MIT, security/history and asset-license checks in
   [#491](https://github.com/eXPerience83/news-bulletin-playlist/issues/491); publish the code
   with the explicit experimental Spotify detector notice while continuing #297 research.
   This is not an assurance that Spotify endorses or permits the undocumented detector.

### Historical implementation milestones

The original P0/P1 RSS/matching roadmap is retained only for provenance in the
[P1 umbrella issue #13](https://github.com/eXPerience83/news-bulletin-playlist/issues/13).
The current Spotify-first architecture supersedes that ingestion/matching path; issues #253-#258
record the detector, catalogue-ingestion, cutover and retirement work.

- **P0 — validated foundation** — provider contracts/watchdog, hardened container/TrueNAS runtime
  and Spotify catalogue/write probes.
- **P1 — completed historical implementation**:
  - [x] **P1.1 / #14** — source, canonical edition and playlist configuration/domain model; completed via #21.
  - [x] **P1.2 / #15** — shared RSS collection and canonical normalization; completed via #22.
  - [x] **P1.3 / #16** — SQLite persistence, migrations and 30-day operational retention; completed via #26.
  - [x] **P1.4 / #17** — deterministic source-to-Spotify episode matching; completed via #27.
  - [x] **P1.5 / #18** — desired-state generation and multi-playlist Spotify reconciliation; completed via #29.
  - [x] **P1.6 / #19** — production Spotify OAuth callback/token lifecycle through the private Web UI; completed via #30.
  - [x] **P1.7 / #20** — integrated engine cycle, scheduler and operational status in the durable runtime; completed via #31.

These historical bullets do **not** describe the current runtime data path or database schema.

Parallel/non-blocking product work such as the playlist cover-art system in #12 may land when its
configuration hook is stable, but it must never block bulletin synchronization.
