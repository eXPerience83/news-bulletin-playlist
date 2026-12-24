# AGENTS.md

Instructions for AI coding/review agents working in this repository.

## Runtime contract

- **Development and required GitHub CI use CPython 3.15.x only:** consult `.github/workflows/ci.yml` and the applicable workflows for their selected versions. `pyproject.toml` declares package compatibility (`>=3.14,<3.16`); CI does **not** directly test 3.14 compatibility. Consult `Dockerfile` at the reviewed SHA for its pinned Python base image tag and digest. The deployed runtime requires independent evidence of the actual running image and digest; source alone does not establish it (see #494).
- Ruff `target-version = "py314"` and mypy `python_version = "3.14"` are deliberate checks against the **declared Python 3.14 package lower bound**, not proof of an active 3.14 Docker runtime; do not move these to 3.15 until the package's minimum supported version deliberately changes.
- Development and CI dependency resolution use the uv pin and checksum in `pyproject.toml`, with a 72-hour `exclude-newer` cutoff. Use an explicit virtual environment and interpreter; do not install pip merely for inventory or change the product's Python compatibility contract as part of tooling work.
- **PEP 758 is supported by the project grammar.** Python 3.14 allows `except A, B:` without an `as` clause. Do not report or rewrite it as invalid merely because an older parser rejects it.
- For Python syntax/compatibility evidence, use a 3.15-aware parser and actual 3.15 CI. For behavior relying on 3.15-only language/library features, verify the **actual deployed image** and review the package's declared 3.14 minimum; an updated Dockerfile alone does not amend that package contract.

## Repository and Git safety

- When working under `/workspace`, set `GIT_CEILING_DIRECTORIES=/workspace` before destructive or branch-changing Git operations.
- Confirm `git rev-parse --show-toplevel` is the intended repository root. If it resolves to `/workspace`, stop rather than risking sibling projects.
- Do not use `git clean -fd`, `git clean -fdx` or `git reset --hard` unless the repository root and impact have been explicitly verified and the task genuinely requires it.
- Work on the requested feature/issue branch. Do not push directly to `main` and do not merge unless explicitly authorized.

## Startup inspection for a forward-only cutover (#630)

When `NEWS_PLAYLIST_STARTUP_INSPECTION=1` is set, a private durable hold marker
must be published before any Spotify cycle (and before migration in the historical
bridge image); it must survive restart even when the env setting is absent. Never automatically start,
wake or reconcile a scheduler, finalize uncertain provisioning or accept Admin
configuration/provider POST/OAuth writes while this process is held. Only the
existing session login/logout POST routes may proceed to provide authenticated
read-only inspection after a restart. All GET status and Admin views
must disclose held/not-production-ready status; healthcheck is only liveness.
Release requires the exact current v11 SHA-256 and a fixed explicit CLI
acknowledgment under the state lock; a running held process never releases
itself. Do not invent a clock timeout or a readback-based guarantee against
an already dispatched HTTP write. The owner does not require a private backup.

## Required local validation

For normal source changes, run the repository gates with Python 3.15:

```text
python scripts/ruff_fix.py
ruff check .
ruff format --check .
mypy src
pytest
```

Treat CI and Container validation as independent evidence; do not claim local tests are CI.

## Commit and Actions discipline

- Keep commits coherent and reviewable, but avoid excessive micro-commits and push churn.
- Batch closely related edits into a meaningful checkpoint, inspect the complete diff, and run the relevant local validation before pushing.
- Do not create or push a new commit for every tiny correction, formatting fix, or intermediate implementation step when those edits can be validated together locally.
- Do not push knowingly broken or obviously incomplete intermediate states merely to use GitHub Actions as the development feedback loop.
- Prefer amending or folding unreviewed intermediate fixups when appropriate rather than creating a long chain of fixup commits.
- A push to an open PR can trigger multiple GitHub-hosted jobs. Treat unnecessary pushes as consuming a finite CI-cost resource even in a public repository.
- Local validation is the normal feedback loop; GitHub Actions is the authoritative integration check at meaningful checkpoints.
- Before merging any PR, compare it with the latest `main`. If the PR is behind, rebase/update it and rerun the required CI. Check `main` again immediately before merge; if it advanced, repeat the update and CI cycle. `mergeable=true` and green CI do not prove that the PR is based on the latest `main`.
- This does not relax scope discipline: unrelated changes still belong in separate issues/PRs. Optimize push frequency, not change scope.

## Review discipline

- Reproduce or prove a finding before changing code. Classify it as a real bug, regression risk, hardening, observability improvement, test gap, or false positive.
- CI validates Python 3.15 only and Container tests the Dockerfile at the reviewed revision. Do **not** infer the production container interpreter from `main`; verify its exact deployed digest. Python-3.15-only behavior also requires a deliberate review of the declared 3.14 package lower bound. Do not claim 3.14 CI coverage.
- Static-analysis findings are leads, not proof. Check reachability, runtime contract and actual data flow.
- Prefer the smallest change that fixes the demonstrated problem and add a regression test.
- Preserve fail-closed behavior around persistence, Spotify reconciliation, OAuth and diagnostics.
- Do not broaden the scope of a PR with unrelated cleanup.

## Spotify and live-system safety

- Unit/integration tests must not perform real network or OAuth operations.
- Local base descriptions retain the 248-character contract. **New playlist activation must render the public-repository attribution footer in the initial Spotify create request** (for bundled and local templates) and reject bases above 190 *before* journaling or provider I/O. After the new destination is durably known, selected-cover upload is a separate best-effort operation whose failure cannot trigger another creation. Explicit later metadata sync also rejects bases above 190 before metadata PUT, preserving local text and independent cover upload. No cosmetic metadata PUT on load, ordinary Save or activation; activation's initial POST description is deliberately attributed.
- Use the disposable LAB environment for destructive Spotify experiments when explicitly requested.
- Production Spotify playlists, OAuth state, `/data`, TrueNAS datasets, metadata and covers must not be modified without explicit operator authorization.
- Read-only production inspection is acceptable only when the task requires it and credentials are already available through the approved environment.
- Treat mutating Spotify 5xx/transport failures as ambiguous until readback proves the resulting state.
- A 429 uses the repository's global Spotify cooldown semantics; do not add ad-hoc retries that bypass them.

## Secrets and diagnostics

Never log, commit, persist in diagnostics, or expose in user-visible errors:

- access tokens;
- refresh tokens;
- Authorization headers;
- authorization codes;
- PKCE verifiers;
- admin passwords or other credentials;
- raw authenticated provider/OAuth response bodies.

One narrow production exception is allowed for #266-style public detector schema drift: the
unauthenticated Spotify Embed/oEmbed response body may be retained, bounded by the detector response
limit, on the first response-contract failure in a consecutive degraded streak. That capture must
never include request headers/cookies or OAuth material, must not be printed to stdout or rendered
inline in the normal diagnostics table, and may be exposed only through authenticated diagnostic
evidence such as the ZIP export. Repeated failures must not create a capture storm.

When temporary raw instrumentation outside that narrow exception is needed for a LAB investigation,
keep it outside committed/product diagnostics, sanitize the final report, and remove temporary
dumps/debugging before finishing.

Diagnostics should otherwise prefer bounded, allowlisted metadata that is sufficient to reconstruct
an incident without exposing raw URI lists or credentials.
For bounded diagnostics exports, derive the exported rows and `truncated` from one SQLite read snapshot; do not combine separately committed list and count queries.

## Architecture invariants

- Portable source JSON v1 is a pure configuration interchange, separate from managed-state
  persistence and production backups. Export effective source definitions with their exact
  processing capabilities; never substitute a generic parser or silently omit a filter.
  Decoding is not installation. Canonical Spotify show ID governs future deduplication;
  imported provenance/local IDs never authorize overwriting local definitions. See
  `docs/PORTABILITY.md` for the contract and staged #542 migration boundaries.
  Admin source downloads use `load_readonly()` under the configuration lock; they
  must not persist legacy migrations, finalize provisioning or require Spotify/OAuth.
- Installed source definitions use the persisted v11 owner inventory and the portable source
  JSON v1 capability contract. Ordinary manual intake remains restricted; importing a complete
  `InstalledSource` does not authorize manual creation with arbitrary specialized parsers/filters.
  Preserve exact capabilities and identities. Historical split-mode v11 requires explicit
  promotion where the operation requires complete owner records; never silently promote on read.
- Source import preview/apply uses bounded session-only uploads, `load_readonly()` and
  the configuration lock; never use provider-backed intake or provisioning snapshots.
  Canonical show identity determines reuse, conflicts allow keep-local/cancel only,
  and every apply rechecks full configuration/pending-provision fingerprints. Reuse-only
  imports never save; explicit new-source confirmation installs owner records atomically.
  On save errors read back before claiming a commit or unchanged state; never retry blindly.
- Individual playlist ZIP exports/imports support v3 only. Exports require persisted
  per-object UUIDv4 identities; missing identities fail closed. Identity preparation remains
  a separate explicitly confirmed operation, never a GET/read/startup side effect. Drafts
  and managed destinations have distinct identities; edits retain them. Downloads include
  durable disabled-source assignments and exact selected JPEG bytes under the configuration
  lock with `load_readonly()`, never provisioning snapshots, provider calls or scheduler wake.
  Source JSON v1, owner-inventory JSON v1, playlist-collection v1 and configuration ZIP v1
  are independent supported formats, not retired individual playlist ZIP v1.
- Portable playlist ZIP import is preview-first and installs only local drafts. Reuse
  pure source planning, never source Apply (one joint managed-state save only). Under
  the configuration lock revalidate the exact session-bound ZIP, state/catalog/pending
  fingerprint, mappings and conflicts; prepare verified byte-preserving content-addressed
  JPEGs before JSON publication. Never extract ZIP paths, overwrite existing assets,
  finalize provisioning or call provider/OAuth/SQLite/scheduler. Unknown capabilities
  block the whole package. UUID/content idempotence is cross draft/managed/quarantine.
  Creating v3 imports that promote an older nested overlay require explicit schema-11
  acknowledgement. Reads, exports and previews do not adopt a newer schema. Imported drafts
  keep exact seconds and dormant policies. ZIP import itself remains provider-free, but a
  separate, CSRF-protected activation may create a NEW Spotify destination only
  with explicit operator confirmation and a byte-precise match to the saved
  draft (sources, artwork, text and second-based bounds). No imported metadata
  grants ownership of an existing remote playlist ID. Existing-destination
  relinking requires a separate reviewed ownership-verification workflow (#634).
  Unconfirmed activation must be rejected before OAuth. On ambiguous state saves
  read back once; never retry blindly. Safe unreferenced prepared assets can
  remain and be verified/reused on a fresh preview.
- One engine can drive multiple playlists, countries and languages.
- The authoritative production architecture is Spotify-first. Runtime playlist decisions must not
  depend on RSS collection, RSS-native identities, RSS-to-Spotify matching or PENDING/AMBIGUOUS
  matching retries.
- An unauthenticated public Spotify show observation drives the change signal. Its already-observed
  aware exact release timestamp may supply lower-priority chronology only after exact source/show/
  episode identity, official catalogue period and bounded future validation. Semantic TITLE wins.
  The official Spotify Web API catalogue remains the episode-data authority for the refreshed source.
- The public Embed/oEmbed surfaces are never the episode catalogue/content source. Do not scrape a
  historical episode list from HTML; persist only the bounded latest-episode detector evidence
  required to decide whether an official catalogue refresh is needed.
- Spotify episode ID/URI is the canonical runtime episode identity. Do
  not create a new RSS identity that then needs matching back to Spotify.
- A normal detector change refreshes only the changed source catalogue. Reuse persisted state for
  unchanged sources and apply playlist retention/ordering locally; do not fan out into all source
  catalogues before an ordinary write.
- Each source catalogue refresh must commit operational episode rows, accepted history and source
  refresh/coverage authority in one SQLite transaction (`apply_source_refresh`). Never commit rows
  separately from trust in engine refresh or stale escalation paths.
- Literal null catalogue slots are unknown identities: retain original provider positions and only
  known episodes, force incomplete/unproven coverage and suppress API latest identity even after
  public enrichment. Unproven sources cannot authorize normal dependent destination reconciliation.
  Preserve the existing narrowly guarded #562 add-only exception for freshly persisted known
  rows from null-bearing catalogues: no evictions, replacement or reordering of existing items.
  Arrays, strings, numbers, booleans and malformed episode objects remain fail-closed.
- Independent detector audits are inactivity-triggered, not fixed-period while normal transitions
  are occurring. A detector or audit failure must preserve last-known-good state.
- Deterministic stale/unavailable desired-item evidence may escalate to refreshing the other
  catalogues for the affected playlist. Ambiguous mutating transport/5xx outcomes still require
  existing readback/snapshot confirmation before retry; 429 still uses the global cooldown.
- Universal semantic title detection is runtime temporal authority, independent of source/parser
  identity. Use source IANA timezone, official catalogue date compatibility and unique DST wall-time
  resolution. Unreviewed structures require bounded corroborating catalogue evidence; token discovery
  alone is not proof. Preserve explicit parsing provenance and retain episodes through the existing
  catalogue/FIRST_SEEN fallback when evidence is insufficient. Never invent minute precision.
- Exact TITLE/PUBLIC playlist ordering uses the physical UTC `edition_at` instant. FIRST_SEEN/coarse
  fallback ordering uses one coherent physical upper bound: the earlier of the real `first_seen_at`
  instant and the end of the source-local Spotify release period converted through the source IANA
  timezone/DST rules. Never splice a catalogue calendar date onto an observation clock. This bound is
  ordering-only: it must not create `edition_at`, upgrade provenance, or change retention semantics.
- Historical parser IDs/layout adapters remain compatibility contracts, not per-source runtime
  dispatch. Temporal evidence and collection filtering must remain independent.
- Temporal detection defaults to AUTO inferred exclusively from the current source catalogue.
  Never inject historical broadcaster layouts globally. Optional temporal_strategy capabilities
  apply after AUTO and must be reusable, bounded and product-independent; disabled preserves fallback.
- PublicReleaseMode (instant/wall_time/disabled) is independent of TemporalStrategy.
  Wall time uses source IANA timezone and shared DST-safe unique resolution, preserving seconds
  and microseconds. Accepted PUBLIC history is forward-only; disabled prevents current reuse at
  the next natural refresh without deleting history. Re-enable may reuse the original instant
  only for incoming FIRST_SEEN; newly validated PUBLIC replaces older PUBLIC history.
- Do not download or store audio.
- Persisted Spotify episode URIs must satisfy the shared episode-URI invariant before reuse.
- A failed source or destination must not unnecessarily block independent sources/playlists.
- ManagedPlaylist.source_ids is durable assignment intent. Effective playlist membership is
  assigned AND source.enabled; disabled assignments are dormant and return on re-enable unless
  explicitly unassigned. Only configured Disable authorizes exclusion; provider uncertainty
  remains fail-closed. Active playlists require at least one enabled assigned source; disabling
  the last effective source is rejected atomically, including pending activation. A mid-cycle
  configuration change must still prevent writes under the old playlist contract.
  Runtime loading atomically pauses previously valid active playlists whose known assignments
  are all disabled, retaining source_ids and destinations without provider I/O. This durable
  recovery keeps Admin available without changing schema; activation after repair is explicit
  and still requires an enabled assigned source. Compilation itself remains strict.
- Database format 1 is the supported Spotify-first persistence baseline; format 2 adds separate
  accepted-episode history; current format 3 widens episode/history provenance to validated public
  release timestamps through a transactional forward migration. This database format is
  independent of the v11 configuration authority. The database filename remains
  `/data/news-bulletin-playlist-v1.sqlite3`. Pre-0.1 private-development SQLite tables/migrations
  are not runtime compatibility targets; future persistence changes need reviewed forward migrations.

## Forward-only configuration authority (#667)

- Owner decision 2026-10-31: migration to v11 is forward-only and BREAKING (no supported downgrade); old-image rollback and full ACL snapshot rehearsal are not release gates. Keep v11 atomic, retain legacy bytes inert, fail closed on corrupt/newer state, test preservation of all installed destinations and provider-free upgrade. Current runtime and Admin require v11; pre-v11 roots must use the documented historical bridge. Retired shadow/rollback and whole-dataset rehearsal tools are not recovery contracts. Preserve the current portable configuration recovery rehearsal, inspection hold, directory locking, private persistence and historical witness. Never touch deployed TrueNAS or Spotify without explicit operator deployment authorization.

- Forward-only v11 conversion must persist byte-identical inherited bundled JPEGs and
  their original attribution to the owner-only, hash-checked /data asset inventory
  before the authority marker, and fail closed on missing/corrupt assets. Cover IDs,
  managed playlists and provider metadata must not be changed by this preparation.
  Do not silently fall back to later image assets after an inherited asset fails.
- Use only `managed-state-v11.json` for runtime/Admin configuration, compiling against the
  active catalog decoded from its persisted owner inventory, not the current image.
  Historical catalog and legacy bytes are immutable forensic evidence. Native fresh roots
  initialize an empty owner inventory and nested schema 11; image presets remain opt-in.
  Existing missing, invalid or pre-v11-only authority must fail closed rather than silently
  initialize or migrate. Read-only access never initializes authority. No downgrade support.
- Reference-guarded owner source/template edits and deletion (#633) are implemented. Keep
  immutable identities and processing restrictions, retired source IDs, dormant assignments
  and duration exceptions, pending provisioning and quarantine guards. Publish inventory
  and overlay changes together via exact-byte CAS; never split them into separate saves.
  Implementation is not proof of complete live CRUD acceptance (#259/#631).
- Historical split-mode owner records and nested schemas are not permission to reintroduce
  the old runtime. Preserve intentional compatibility readers, the immutable migration
  witness and explicit historical bridge/normalization contracts in `docs/PORTABILITY.md`.
  Never delete legacy bytes, journals or artwork merely to pass validation.
  During inspection hold, GET handlers use read-only snapshots and never finalize provisioning.

## Versioned playlist ordering and portability (#660)

- Nested managed overlay schema 11 is distinct from the outer operational
  v11 authority and its immutable historical witness. Do not promote the
  nested overlay on read/startup; explicit promotion requires acknowledgement.
  Offline normalization of older nested schemas requires a stopped runtime, exact current
  state digest, documented confirmation, backup and no pending provisioning. Preserve
  the documented hold and exact-byte publication guards.
- New provisioning journal writes use canonical schema 4 with an explicit nullable
  ordering override; legacy schemas 1–3 remain read-only compatible for pending
  recovery. Recover from that recorded intent, not a later draft edit, and never
  retry an ambiguous creation merely to retire an old journal.
- ZIP v3 carries the nullable ordering override and explicit owner-template
  closure (or null for a standalone draft). Individual playlist ZIP v1/v2 are
  retired: reject them, rather than restoring legacy codecs or silently changing policy.
  Historical archive conversion belongs to the documented bridge.
- A standalone ZIP v3 UUID colliding with a linked local draft is not identical,
  even when its current fields and artwork match. Preserve both the local
  authority and the link; require operator conflict resolution.
- Full portable configuration recovery is separate from individual ZIP import. Preserve
  complete owner/template/source closure, artwork, associations and provenance, strict
  limits and preview/Apply revalidation. The offline restore core accepts only eligible
  fresh v11 authority or an exact already-restored no-op. No bulk HTTP restore is implied.
  Portable configuration is not a backup of OAuth, SQLite, pending writes or live
  Spotify destination bindings. See the current sections of `docs/PORTABILITY.md`.

## Documentation and external contracts

- For Spotify endpoint/scopes/limits/response-contract claims, verify current official Spotify documentation before treating a claim as a defect.
- Treat database format 1 / 0.1.0 as the first supported persistence compatibility baseline. Pre-0.1 RSS/matcher/planner documents and schemas are historical provenance, not upgrade targets for the current database.
- The owner explicitly decided on 2026-10-12 to publish the project software under **MIT**, with `Copyright (c) 2026 Roberto Ribes`. Preserve the LICENSE, Python package/image license metadata and author notices. Do not assume MIT grants rights to Spotify data, third-party marks or unreviewed cover assets. Preserve the reviewed public-repository security/history and asset-provenance boundaries.
- Keep `pyproject.toml`, 3.15-only CI, the Dockerfile's pinned Python base image tag and digest, release documentation and review-agent configuration consistent. The declared 3.14 lower bound remains until deliberately changed with compatibility evidence; published production runtime must be identified separately from source metadata.
- Keep the README **Playlists** index synchronized in the same change whenever a public production playlist is added, removed, renamed or replaced. Never list private, test or merely built-in-but-unpublished destinations.
- Root `AGENTS.md` applies repository-wide and should be updated when an invariant changes materially.
