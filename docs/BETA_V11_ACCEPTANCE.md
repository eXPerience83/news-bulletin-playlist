# Forward-only v11 / 0.3.0b1: controlled beta acceptance

**Status (20 November 2026): PRs #646, #647, #640, #649, #650 and #651 are merged into unreleased 0.3.0b1 `main`; no beta image published, no TrueNAS migration or real Spotify acceptance. The release command now rechecks the complete local migration report under one root lock before allowing any writes.**

## Release boundary: BREAKING / no supported downgrade

- **Fresh v11** installations start with zero installed sources, templates, drafts and Spotify destinations. Thirteen image-owned source examples and seven playlist examples are **read-only until explicitly selected**. A source preset is downloaded and imported through preview/confirm; a playlist example becomes a local draft only after its required sources are installed and enabled. These actions are provider-free. Creating a real Spotify playlist is a separate explicit activation.
- **Existing v6–v10** installations migrate once through the documented historical bridge to the owner-controlled `/data/managed-state-v11.json` authority, keeping their frozen source/template definitions, existing Spotify destination IDs, assignments, managed policies, drafts, cover references and pending/quarantine records. Historical `/data/managed-state.json` remains **inert evidence**; it is not a fallback if v11 is damaged.
- The transition is **forward-only**. Older images do not support v11 and image-only rollback is **not** a recovery path. Do not downgrade, delete a v11 witness, edit schema versions, reimport legacy state, recreate destinations or reset OAuth to repair a failed cutover.
- Source JSON and playlist ZIP v3 are portable configuration artifacts; ZIP v3 can include the selected/template JPEG and attribution, **not** the complete cover library, OAuth, Spotify destination IDs, SQLite/WAL or journals. They are not full `/data` backups. **Operator choice (2026-11-05): no private/full `/data` backup and no copy-based migration rehearsal for the contemplated cutover.** This removes a recovery safeguard and knowingly accepts manual rebuilding and possible loss of local IDs/bindings, secrets, history or cover assets. It does not make an old-image rollback available.

## Completed isolated gates (not production acceptance)

- PRs #585–#587: forward-only runtime/Admin, truly empty fresh install, optional source presets and playlist-example-to-local-draft flow.
- PR #589 / #553: synthetic v6–v10 migration and four preserved destination IDs, isolated SQLite/WAL, portable JSON/ZIP between independent data roots, idempotence, corruption and stale-write failures.
- PR #590 / #528: initial Spotify creation description includes bounded attribution; selected cover is attempted **only after** the destination is durably known. Failed cover, 429/5xx/transport and uncertain provisioning cannot trigger duplicate playlist creation; later metadata/cover synchronization is explicit.
- #527 owner cover UI and asset store already exist in code: authenticated bounded upload and private preview, local draft/managed selection, return to bundled/default cover, no upload on local Save, safe content-addressed ownership. Actual persistent TrueNAS uploads and real Spotify behavior remain unaccepted.
- #562 add-only degraded catalogue logic is covered by isolated tests. A `null` slot is not proof of absence; additions use only positively observed eligible IDs, cannot exceed cap or evict/reorder old items, and uncertain POSTs are fenced. This **does not** prove the live RNE incident is resolved.

## Packaged-image migration gate (offline, synthetic only)

The CI Container workflow and the manual immutable-beta publication workflow
both run `bash scripts/verify-v11-container-cutover.sh <built-image>` against
the **exact local Docker image**. The script seeds a disposable volume with four
fictional Spotify destinations and schema-v10 settings, verifies current startup
rejects the legacy-only root, explicitly converts the synthetic fixture,
then boots v11 with `NEWS_PLAYLIST_STARTUP_INSPECTION=1`, asserts the full read-only
`inspection-report` is `held/matching` with the same four identities, all
source/template records and persisted historical artwork, then restarts the
same volume **without** the inspection env var and verifies the hold and
state digest persist unchanged. Every test container uses `--network none`:
there is no real Spotify/OAuth traffic, no original TrueNAS `/data`, no
GHCR tag movement and no permission to publish. This is a packaging/integration
gate, **not** a substitute for #421 old-container remote-write clearance or
#631 acceptance of the real installation.

## Optional read-only legacy baseline before a supervised cutover

Only the historical bridge image documented in [PORTABILITY.md](PORTABILITY.md)
includes the supported pre-cutover command `news-playlist legacy-preflight
--data-dir /data --expect-destinations 4`. Current images reject pre-v11 roots
and no longer expose this command. It reads the original v6–v10 JSON without writing
an authority, SQLite, OAuth, credentials, journals or cover files. It captures
an original SHA-256, **every** destination ID, source parser/filter/temporal
policies, playlists and limits, owner templates and all inherited cover IDs.
It refuses damaged files, symlinks, duplicate JSON members, a pre-existing v11
authority and changing legacy bytes. The count check fails if four destinations
are not present, but passing the check does **not** authorize migration or
Spotify writes. An old v0.2.3b1 writer may not honor the preflight's
cooperative directory lock; quiesce the old instance independently.

**For a future separately authorized TrueNAS session only**: the operator
can run the historical bridge's preflight with a **read-only bind mount and networking disabled**. Never run
these commands against production without that separate permission.

```sh
docker run --rm --network none --read-only --user 568:568 \
  --mount type=bind,src=/mnt/Pool1/news-bulletin-playlist,dst=/data,readonly \
  --entrypoint news-playlist \
  ghcr.io/experience83/news-bulletin-playlist@sha256:169391f159a8bb65dcf25ef010f11ab4ec43c43c5acea3d6f76a368f7671799a \
  legacy-preflight --data-dir /data --expect-destinations 4
```

After the **separately approved** held v11 first boot, compare preflight
`legacy_state_sha256` with the held report's `historical_origin_sha256`;
compare `sources`, `playlists`, and `owner_templates` record for record,
and preflight `historical_cover_ids` with held
`historical_covers[*].id` (each of those covers must also be verified).
Do not share the full report, which may include private destination IDs,
in GitHub issues. This does **not** back up /data or verify Spotify's previous
in-flight writes (#421), and is not a replacement for actual held
acceptance (#631).

## Before any separately authorized publication

1. Freeze and record the **exact current `main` commit SHA**, package version and all intended changes. Check that CI (Python 3.15, Ruff, formatting, mypy, pytest) and the **independent Container** workflow are green for that exact revision. Check no unresolved review/blocking findings and rerun after any new commit.
2. Validate the intended official Python base image tag and digest in the candidate [Dockerfile](../Dockerfile) at the frozen SHA, and ensure the container smoke test covers startup, web health and durable restart. Identify the deployed runtime separately from evidence of the actual running image and digest; production acceptance remains tracked in #494. Declaring package support for 3.14 and using Ruff/mypy 3.14 compatibility checks is **not** the same as running 3.14 in current CI.
3. Review the breaking notes, v11 source/playlist opt-in UI, issue #527/#528 outcomes and #562 negative cases (capacity, 429, ambiguous POST, stale partial catalogue, exact readback). Existing four real playlists must never be treated as disposable test fixtures.
4. Obtain **explicit operator permission** before any GHCR workflow, release/tag, TrueNAS update, OAuth activity or real Spotify write. The normal **Publish edge AMD64** workflow moves `edge`/`edge-amd64`, not merely an immutable beta-only channel. The PR-candidate workflow is for a reviewed **open PR**, not already merged `main`. Do not silently invoke either as a substitute for approval. Do **not** create a stable `vMAJOR.MINOR.PATCH` tag or move `stable`/`latest` for this beta.

**First boot of the historical bridge must be held before migration:** set `NEWS_PLAYLIST_STARTUP_INSPECTION=1` **before the first v11 container boot**. The persistent hold is written before v6-v10 conversion, blocks the scheduler/provider writes and Admin mutations, and survives restarts. While held run `news-playlist inspection-report --data-dir /data` and require `gate=held`, `legacy_comparison=matching`, `safe_to_review_without_spotify_writes=true`, and every reported check true. Compare all four original Spotify destination IDs, all actual installed sources and their parser/filter/temporal capabilities, artwork and auxiliary OAuth/SQLite/journal evidence. Only a later independent operator decision can authorize `inspection-release` for an exact v11 SHA while the service is stopped. The release command revalidates the entire local migration report under the same lock before changing the gate; only then may the operator restart without the hold. **Without** inspection mode, a configured normal boot can immediately write to Spotify. The hold does **not** cancel an older container's previously dispatched remote request (#421). See the [incident runbook](V11_UPGRADE_INCIDENT_RUNBOOK.md).

## Separate operator-controlled TrueNAS acceptance (NOT executed)

1. Record running image ID/digest and sanitized installed state, including the **four existing Spotify destination IDs**, source assignments, descriptions, cover choices, duration/cap/retention policies and pending journals. Never put OAuth tokens, secrets or raw private `/data` in issues.
2. Stop/quiesce the application and ensure no second worker shares production `/data`, OAuth or Spotify scheduling. The operator has **explicitly declined the otherwise-recommended full `/data` backup and isolated copy-migration rehearsal**. Document the accepted loss/reconstruction risk; never report either safeguard as completed. Verify the old process has exited and that no unresolved uncertain remote write is assumed canceled.
3. After a **separately authorized** publication/deployment decision, use the immutable historical bridge digest documented above (not a current candidate or source commit) and start a single TrueNAS bridge instance with the persistent `NEWS_PLAYLIST_STARTUP_INSPECTION=1` hold already configured. Check the migration report and four destination identities **before any normal scheduler cycle**. `/healthz` only proves liveness; it cannot certify migration correctness.
4. After the hold report matches and the old-container remote-write uncertainty (#421) is resolved or safely contained, seek **separate** permission to release Spotify reconciliation. Stop the held service, read `news-playlist inspection-status --data-dir /data`, run `inspection-release --data-dir /data --state-sha256 <exact-v11-SHA> --confirm I-REVIEWED-V11-ENABLE-SPOTIFY-WRITES`, remove the hold and observe the first controlled run. Any live #562/#527/#528 tests still require their own approval and disposable LAB destinations when applicable; never use the four public playlists for destructive experiments.
5. Observe follow-up cycles, restarts, 429 cooldown and pending/snapshot behavior; document only sanitized evidence. Mark #527/#528/#562 completed **only after** their relevant real acceptance, then separately decide #565 beta/stable promotion.

## On failure

Stop the candidate and **leave the remaining v11 state, logs and journals unmodified** for read-only investigation. There is **no independent pre-cutover backup by operator decision**, so exact restoration may not be possible and manual rebuilding may be required. Do not treat reverting an image tag as rollback or delete a v11 authority/witness to trick an older image into loading. Any reconstruction or re-provisioning requires a separate deliberate decision; **no supported old-image downgrade exists**. Do not publish stable, alter the four existing destinations or clear credentials merely to force another try.

See [release channel semantics](RELEASE_CHANNELS.md), [TrueNAS installation](DEPLOY_TRUENAS.md), [source/ZIP portability](PORTABILITY.md) and [cover storage](CUSTOM_COVER_ASSETS.md).
