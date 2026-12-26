# Portable configuration v1 and staged migration (#542)

Decision baseline: 2026-10-27, main
`5d5256e47b3051e5aa2b5abd3517e080d8276fda`, and the
[owner's revised priority](https://github.com/eXPerience83/news-bulletin-playlist/issues/542#issuecomment-6447871274).

**Implemented:** a pure source JSON encoder/decoder with strict validation,
individual/batch export and lossless definition round trips, plus authenticated
Admin source downloads (#547). Decoding returns data; it does **not** install sources,
change persistence, or activate anything. Authenticated source upload, preview and
explicit apply are implemented in #549. Playlist ZIP export is implemented in #550.
Playlist ZIP preview/import as editable local drafts is implemented in #551.
The earlier v8–v10 adoption and rollback notes below are historical design context.
**Unreleased `main` now uses forward-only v11** as the single operative configuration
authority (#552); fresh roots contain **zero** installed sources, templates and
destinations. Image source and playlist examples are explicitly imported/converted
into local configuration. Existing v6–v10 installations must migrate first using
the documented bridge image, preserving their identities and historical catalogue.
There is no supported downgrade after cutover. Do not use an old `managed-state.json` file to recover a damaged v11.
Before a future *authorized* live migration, a one-off independent full `/data`
copy is prudent; **portable JSON and ZIP are not production backups**.
Acceptance on isolated synthetic roots is tracked by #553 and later beta gates by
#565. No release/image or live migration is implied by code merged into `main`.

## Native v11 first boot (#667)

Fresh empty or explicitly claimed roots now publish an empty owner inventory
and nested overlay schema 11 directly. Image examples remain opt-in. No
schema-10 overlay, legacy materialization or candidate is generated on this
path. The same directory lock, private-file permissions, authority marker,
no-overwrite publication and fsync contract remain in force. Interrupted
publication with an existing authority marker cannot be reclaimed as fresh.

The outer operational format remains v11. A native root has a distinct
version-1 `news-bulletin-playlist.native-v11-origin` witness in
`installed_catalog`, with an immutable digest of the canonical witness in
`migration_origin_sha256` (the historical field name is retained; no original
legacy file is implied). The witness denotes the empty initial closure only;
owner revisions and managed edits preserve it. The operational reader accepts
the existing frozen legacy catalog unchanged, including previous synthetic
empty-v10 first-boot documents. The legacy sidecar reader does not accept the
native witness. Older operational readers reject native roots; do not
downgrade them. The first-boot inspection report rejects an unexpected legacy
managed-state file in a native root.

This change does not normalize existing nested overlays, retire any archive
version, or change migrated installations on read or restart. Explicit
ordering/import schema acknowledgement remains for older overlays only.

## Separate native and historical startup paths (#667)

Normal startup and writable Admin now open an existing v11 authority through
the same native initialization path as a fresh installation, without calling
the legacy conversion entrypoint. Retained historical files are inert. A
missing or invalid authority is rejected rather than converted again.
**Current runtime refuses pre-v11-only roots before SQLite, OAuth, provisioning
or inspection writes.** Use the historical bridge image by immutable digest:
`ghcr.io/experience83/news-bulletin-playlist@sha256:169391f159a8bb65dcf25ef010f11ab4ec43c43c5acea3d6f76a368f7671799a`
(commit `bb91f68e317c7cfb5e921dd557ac0ea825463080`) for an explicitly authorized
forward migration with startup inspection held. Verify the complete migrated
authority and release the inspection fence explicitly before normal operation.
Never use the bridge to downgrade a current authority. The old conversion
helper remains for synthetic fixtures; current startup never calls it.
The pre-cutover `legacy-preflight` CLI is available only in the historical
bridge, not the current image. See [beta acceptance](BETA_V11_ACCEPTANCE.md)
for the read-only bridge command. Read-only runtime and Admin access (including export
and import preview without OAuth) also require an existing valid v11 authority.
They never initialize, migrate or read pre-v11 state as a fallback. Historical
offline inspection remains separate.

The historical witness and current v11 reader, inspection fence, overlay
normalization, migrated artwork and provisioning recovery remain supported.
Restart tests prohibit the legacy conversion call on native and migrated v11
roots, including damaged authorities.

## Explicit offline nested overlay normalization (#667)

Existing operational v11 documents may contain nested schema 6–10. Stop the
runtime and any other writers, and retain a complete offline dataset backup
before performing the following one-time operation. Do not use this command
on a running installation or on pre-v11 data. The confirmation is the
operator's assertion of offline exclusivity; the CLI cannot prove it.

1. Run `news-playlist inspection-status --data-dir /data` and record the current
   v11 state SHA-256.
2. Run `news-playlist normalize-v11-overlay --data-dir /data --state-sha256 SHA
   --confirm I-STOPPED-RUNTIME-NORMALIZE-V11`, replacing SHA with the exact
   full lowercase digest.
3. Review the returned old/new schema and state digests, then restart normally.

The operation rejects a held inspection gate, missing/invalid v11 authority,
stale digest, and any pending provisioning journal (including unreadable or
symlink entries). Resolve an ambiguous activation using the existing recovery
workflow first; never delete a journal just to pass this gate. No journal,
legacy file, OAuth, history, owner inventory, artwork or origin evidence is
rewritten. Canonical serialization adds nullable/empty fields but retains
existing IDs (including absent portable UUIDs), policies, selections and
quarantine. The effective runtime must compare equal and the original overlay
must round-trip exactly when projected back to its original schema. Publication
uses the existing exact-byte CAS and atomic durability protocol. A current
schema-11 authority is a no-op; ordinary reads/startup do not normalize older
overlays. This is a forward-only schema adoption; use the offline dataset
backup for rollback, not an older writer.

## Runtime playlist ZIP support — v3 only (#667)

Following the successful real portable recovery rehearsal on 28 November 2026,
Admin exports playlist ZIP v3 by default and accepts only v3 playlist uploads.
Explicit older export versions return HTTP 400; retired v1/v2 import routes
return HTTP 410 after authentication (inspection hold still returns HTTP 423).
Source JSON v1, owner-inventory JSON v1 and the configuration-v1 ZIP envelope
are independent formats and remain supported. The linked and standalone v3
preview/apply paths retain separate confirmation and full Apply revalidation.

Historical playlist ZIPs need the last compatible bridge image for offline
conversion. Keep the immutable image
`ghcr.io/experience83/news-bulletin-playlist@sha256:169391f159a8bb65dcf25ef010f11ab4ec43c43c5acea3d6f76a368f7671799a`
(commit `bb91f68e317c7cfb5e921dd557ac0ea825463080`).
Do not use a bridge to downgrade an already upgraded live dataset. The older
sections below describe historical compatibility contracts, not current Admin
routes. Individual playlist encoding and decoding now support only ZIP v3; the
legacy encoder/decoder branches have been removed. Negative tests construct
historical-shaped packages independently to ensure rejection. ZIP v3 retains
the same 2 MiB limit and strict archive/manifest/source/artwork validation.
The linked importer exposes only `preview_linked` and `apply_linked` for
ZIP v3. The standalone `preview` and `apply` service methods likewise accept
only standalone ZIP v3. Both require explicit schema v11 acknowledgement
when a creating import promotes an older local overlay. Old v1/v2 session
kinds and service dispatch have been retired; historical compatibility
method names below refer to the bridge image.

## ZIP v2 Admin workflow (historical bridge only; integration #646)

Admin offers an explicit **complete ZIP v2** download for objects with a prepared
portable identity via `/admin/playlists/export.zip?kind=...&id=...&version=2`.
Legacy ZIP v1 remains available separately and is still rejected when its format
would discard dormant template policies.

ZIP v2 upload uses `/admin/playlists/import/v2/preview`: the read-only
session-bound preview displays source mappings, differences, conflicts, complete
owner template and dormant exceptions. The separate, CSRF-checked
`/admin/playlists/import/v2/apply` requires explicit confirmation and revalidates
the exact staged document and current v11 state under the configuration lock.
On success, it atomically installs owner sources, the full template and an editable
local draft, with verified cover bytes and credits. This **does not** create, link,
enable or write any Spotify destination. Overlay-only source matches and
nonidentical capabilities fail closed; these cases remain an explicit #633
reconciliation gate, not silent duplication or a forced overwrite.

During startup inspection hold, POST preview/apply and all other configuration
writes return the existing locked response. The held draft editor displays the
inspection warning. Neither portable ZIP version is a complete `/data` backup.

## Bulk playlist export (#667)

Administration → Playlists offers **Export all ZIP v3**. The authenticated
GET endpoint `/admin/playlists/export-all.zip` reads one configuration snapshot
under the existing configuration lock, including paused playlists and hidden
or standalone drafts. It never prepares identities or contacts Spotify.
Missing identities, quarantined drafts or any unexportable member fail the
whole download.

The outer collection is a separate version-1 format, not playlist ZIP v4.
It contains unchanged individual ZIP v3 files sorted by portable UUID and a
canonical manifest with kind, UUID, path, size and SHA-256 for every member.
The manifest has its own SHA-256. Limits are 256 members and 64 MiB of member
payload. An empty collection is valid. Individual export routes are unchanged.

This is not full configuration recovery: unreferenced owner templates and
sources, Spotify destination IDs, OAuth, journals and SQLite are not included.
The collection inspector validates only; bulk Apply remains future work.

## Owner inventory export (#667)

Administration → Playlists → Installation-owned templates offers **Export owner
inventory** (`GET /admin/playlists/owner-inventory.json`). The authenticated,
read-only download uses one v11 authority snapshot under the configuration lock,
including during startup inspection hold. Missing or invalid authority fails
closed; it does not initialize or migrate legacy data.

The version-1 JSON envelope (`news-bulletin-playlist.owner-inventory-export`)
contains the existing owner inventory codec, complete source order and all
owner templates, including unused and dormant references. Existing source
overrides are folded into the exported effective source definitions without
changing the installation. Retired source identities and stored attribution
records are retained. Historical split-mode v11 requires explicit promotion
before this export; it is not silently normalized by a GET.

Each distinct template cover ID has its original JPEG bytes (canonical base64),
size, SHA-256 and attribution. Uploaded cover IDs are content-address checked.
The canonical payload has a SHA-256; this checks integrity, not authenticity.
Limits: 256 artwork records, 192 KiB per JPEG, 96 MiB for the JSON envelope.
Empty inventories are valid. All template artwork must be available; failure
produces no attachment.

The pure inspector validates the document without installing anything.
This is a reusable component for full configuration portability, not a full
installation backup or import endpoint. Playlist instances/drafts, destination
IDs, historical migration witnesses, credentials, journals, SQLite and
non-template artwork are not part of this export. Stored attribution for other
covers is retained as inventory metadata, not an assertion their JPEG is present.

## Complete portable configuration ZIP (#667)

**Export configuration** in Admin Playlists downloads `configuration-v1.zip`
(`GET /admin/playlists/export-configuration.zip`). This is an authenticated,
read-only v11 snapshot, including during inspection hold. The existing owner
inventory JSON and playlist collection ZIP are embedded byte-for-byte in a
distinct canonical ZIP envelope (not playlist ZIP v4).

The four fixed stored entries are manifest.json, manifest.sha256,
owner-inventory-v1.json and playlists-v3-collection.zip. The manifest records
both component sizes and hashes and the exact managed-template associations:
an owner template ID or a draft portable UUID for every managed member.
The inspector validates both components, matching effective source definitions,
owner policies and artwork across them, and validates local-draft associations.
A managed member based on an independent local draft may contain a template
derived from that draft; it must not be misclassified as an owner record.

Before stable publication, the version-1 configuration manifest supports an
optional `draft_provenance` array, sorted by portable UUID, with the exact
validated inert metadata string for each previously imported draft. It is
omitted when empty; the new reader accepts earlier manifests without this
field, while older readers reject the extension rather than discard it.
Individual ZIP v3 files and the collection format are unchanged: the full
configuration ZIP is required to retain this additional historical metadata.
The existing bounded manifest limit applies; oversized provenance fails closed.

The export holds the configuration lock from opening the v11 authority through
construction and validation. Missing authority, split-mode v11, unprepared
portable IDs, quarantined drafts, unavailable artwork and inconsistent component
closure fail the entire download. Empty native v11 inventories are valid.
The outer archive is limited to the sum of the existing component limits plus
512 KiB for its manifest/envelope; it permits no ZIP64, extras, comments or
compression. Its inspector is inert, not an upload endpoint. Before introducing
bulk upload, review peak memory, input limits and staged validation.

This package preserves portable configuration, not an exact operational
backup. It does not include Spotify destination IDs, credentials, SQLite,
journals, historical migration witnesses or unreferenced artwork outside the
portable inventory. Source overrides travel as effective definitions and
original enabled/hidden flags are observational, never activation intent.
Import/apply, conflict resolution, safe relinking and isolated recovery
acceptance remain separate work. Do not retire older formats until that gate.

## Initial offline configuration restore core (#667)

The backend-only ConfigurationRestoreService provides read-only preview and
explicitly confirmed Apply bound to the exact ZIP and exact v11 authority bytes.
It initially accepts up to 16 MiB of portable configuration; the wider export
limit is not a promise that every export can be restored by this first core.
No HTTP upload or Admin Apply is exposed yet. Only an initialized fresh v11
authority with empty historical and current configuration and no pending
provisioning is eligible; an exact already-restored candidate is a verified
no-op. Nonidentical existing state is never replaced.

All incoming owner source IDs, source order, retired IDs, owner template IDs
and policies are retained. JPEGs are installed byte-for-byte under content
hash IDs; owner references and credits are remapped together, and conflicts
fail closed. Original drafts keep their IDs; managed members become separate
editable drafts linked to their owner template with the same portable UUID and
observational metadata. No Spotify destination, enablement or relinking is
inferred. Original draft visibility is retained. For managed-to-local-draft
associations, the full original draft is restored separately, and the
recovered current projection keeps the original draft UUID in inert
`recovered_from_draft_uuid` metadata. A linked parent retains its owner
template reference; a standalone parent is not promoted or duplicated as an
owner template. Full configuration re-export preserves both records and the
observational metadata even after another restore. The historical UUID does
not impose a live policy dependency (it may outlive an explicitly deleted
draft); it never authorizes a Spotify operation. Exact relinking to the
original shared policy, if requested, still needs an explicit workflow before
exposing recovery in Admin. Larger archive acceptance also remains open.

The candidate is validated entirely in memory before any writes. Apply
prepares immutable content-addressed JPEGs, then publishes owner inventory and
overlay with one existing exact-byte v11 CAS. Safe orphan JPEGs may remain on
failure; no partial configuration is published. If CAS reports failure, one
readback distinguishes the previous state, observed candidate, or ambiguous
outcome; never retry blindly. Observed candidate is not proof that a failed
fsync became durable. Recovery/re-export tests run on isolated roots, not
production. UI staging, bounded upload, conflict policy, and independent
review remain required before enabling this workflow.

## Private offline recovery rehearsal (#667)

The CLI can exercise the actual configuration restore core, reopen the restored
authority and re-export it without installing anything in a live data root:

```sh
news-playlist rehearse-configuration --archive /path/to/configuration-v1.zip
```

Run from a disconnected disposable environment using the compatible image or
Python environment. Only the input ZIP is read; no `--data-dir` is accepted.
The workspace is an automatically removed temporary directory (ensure adequate
temporary space). The command compares source definitions/order, retired IDs,
owner template records including exact policy serialization, JPEG bytes and
attribution, playlist UUIDs, policies, draft visibility, associations and inert
provenance. Managed records must become inactive drafts, never Spotify
destinations. It reopens the store, verifies repeat preview/Apply is a no-op
and reports aggregate counts and archive digests, not IDs or private contents.
An uncertain commit or mismatch fails the rehearsal. This is portable
configuration recovery, not operational backup, relinking or a production
restart; the same 16 MiB restore input limit applies.

## ZIP v3 and optional playback ordering (#660; draft PR #661)

ZIP v3 uses the bounded ZIP v2 envelope and source/owner-template validation,
with an explicit `playlist.ordering_override` (null, `edition_at_desc`, or
`latest_per_source_first`). The effective `playlist.ordering` must agree.
`template: null` represents a standalone local draft with only its assigned
source closure; managed and linked-draft archives retain the complete template
and its dormant sources/exceptions. Unknown or inconsistent ordering values
fail closed. The v1 and v2 decoders keep their existing contracts. Legacy
exports refuse **any explicit ordering override**, including explicit
`edition_at_desc`, because they cannot distinguish that choice from inheritance.
Use ZIP v3 to preserve it; objects with a null override retain their historical
legacy export behavior.

Admin offers ZIP v3 export at the same authenticated endpoint with
`version=3`. The v3 multipart preview automatically distinguishes a linked
owner closure from a standalone draft, and stages the archive in a
version-bound session. The separate CSRF-protected apply route requires
explicit confirmation and rechecks the authoritative configuration. A v3
import explicitly adopts **nested managed overlay schema 11**; this is not a
new outer operational v11 envelope or a change to its immutable migration
witness. No upgrade occurs merely by reading, restarting or previewing.
Older binaries cannot read the new nested schema; rollback requires compatible
complete state, not just portable archives. Imports never create or link
Spotify destinations. Standalone v3 drafts do not fabricate an owner template.
An explicitly standalone ZIP v3 UUID cannot be considered identical to a
linked local draft, even if current fields and artwork match: the different
owner closure is a conflict. Preview and Apply refuse it without writes.

The Admin playback order selector persists an independent managed override or
draft default. Editing a draft does not modify an already managed destination.
Provisioning writes one canonical journal schema 4 with an explicit nullable
ordering override. Legacy schemas 1–3 remain readable for pending recovery;
reading them never rewrites their bytes. A normal confirmed destination
transition writes schema 4; known destinations finalize without a second
creation, and ambiguous creations still require operator recovery. Old images
cannot read schema 4. Never delete a pending journal to downgrade or to retire
the legacy decoder. Recovery uses the recorded choice, not the possibly edited
draft. Explicit reset to inherited ordering
does not downgrade the state schema. Startup inspection hold forbids writes
and import previews. See [ordering semantics](TIMEZONES_AND_ORDERING.md).
This is future feature work; #657's v2 acceptance and current stabilization
remain independent.

## First-boot durable owner inventory — pre-activation stage (#633)

New direct v6–v10 -> v11 cutovers now include an `owner_inventory` object
**inside the same canonical, atomic `managed-state-v11.json` authority**
as the pre-existing `installed_catalog` provenance and `managed_overlay`.
It contains a separate, strict original source-order vector; complete
portable-capability-validated source definitions (split into at most 100
definitions per bounded chunk); and the independent versioned owner
template records described below. Even an empty clean install persists an
empty inventory, never implicitly installing image presets.

The historical `installed_catalog` is retained as **immutable forensic
evidence** of what the old image/owner configuration contained. The new
owner records are loaded and *checked for exact equivalence* to that
evidence on each v11 parse; missing source IDs, duplicate/unknown parser or
filter versions, changed source order, truncated dormant duration
exceptions, changed template defaults or otherwise malformed owner
metadata **block the entire state read**. They never silently reconstruct
from the image. The original file, OAuth, SQLite and Spotify are untouched
by inventory creation. A normal managed-overlay CAS preserves the owner
inventory unchanged.

The v11 runtime and Admin now compile and read their **active catalog from the
persisted owner inventory**, not from the current image or the historical
catalog. However, #633 is not complete: the historical owner records still
lack full mutable, reference-safe Admin CRUD, and initial evidence-equivalence
checks must be versioned before legitimate edits are allowed. Old v11 beta documents lacking
`owner_inventory` are **rejected fail-closed** rather than silently
falling back to old frozen presets; they require a separate explicitly
reviewed conversion, never a GET-time repair. Missing fields must not be
guessed/recreated. Do not claim #633 complete on the basis
of inventory persistence alone. Historical cover JPEGs and attribution
must also be installed durably through #637 before production acceptance.

## Historical template owner records — isolated codec (#633)

Before replacing the live v11 authority's frozen `IMAGE_PRESET` templates,
`owner_template_records.OwnerTemplateSet` establishes an independent,
canonical and strictly decoded **owner-owned template data contract**.
It preserves original template IDs (including names without the
`custom_` prefix), exact names/descriptions, country/language ordering,
default source IDs, retention and episode limits, cover references and
every duration exception including UTC-fold and microsecond precision.
The source-closure validation considers **all** installed sources, not just
currently selected sources; dormant, later-applicable exceptions are retained.
Missing identifiers, duplicate keys, bad policy numbers and unrecognized
ordering are rejected without fallback.

The codec also supports pure ID-stable edit and delete-with-reference-guard
operations. Existing creation/edit validation of newly created local drafts
remains unchanged; legacy high bounds are **not** silently truncated to the
100-character/100-episode editor defaults. Its validation and serialization
do not contact the network, Spotify, SQLite or the current container image
catalog. A zero-record set is a valid starting point for clean installations.

Offline v6–v10 regression tests compile the original four managed destinations
from re-decoded historical source/template data and assert exact
`EngineConfig` equality, including parser/filter, disabled assignments,
destination IDs and duration policies. **This is a fidelity proof only.**
The live v11 runtime and Admin use the persisted owner inventory as their
active catalog, while full owner CRUD and post-migration edit semantics are
still pending. Cover JPEG **bytes**
are not embedded in this template codec: their durable `/data`
materialization and attribution are addressed separately in PR #637.
Code from specialized parsers remains in the application and must stay
version-capability validated, never imported as executable content.

## Verifying the migration without Spotify writes

After a direct, operator-initiated v11 cutover in
`NEWS_PLAYLIST_STARTUP_INSPECTION=1` mode, run **inside the new container**:

```sh
news-playlist inspection-report --data-dir /data
```

The command reads the same locked v11 authority and the **inert original**
`managed-state.json`; it does not copy the dataset or call Spotify, OAuth,
SQLite, the scheduler or an external service. Output is JSON showing the
persisted v11 SHA-256, first-boot hold state, every Spotify destination ID
(including paused ones), all source IDs and parser/filter/time strategies in
their retained order, per-playlist source selection and duration policies,
historical template exceptions (including dormant ones), and a validity
check of owner-persisted cover bytes.

It verifies that the on-disk legacy JSON SHA-256 matches the frozen migration
origin. If they differ it **fails closed**; if the user has subsequently
edited a playlist then the report explicitly flags the divergence rather
than presenting an old/new equivalence claim. The return code is 0 only when
the inspection hold is active and all current comparison checks pass; 1
means there is something to review, and invalid state produces an error.
Both successful output and a green container healthcheck are **technical
inspection evidence, not permission to release the gate**. The report always
includes `ready_for_production: false` while #633 historical overlay
reconciliation, #631 live acceptance and #421 hard-stop remain unresolved.

The report does not reconstruct or repoint Spotify playlists and does not
replace the final explicit `inspection-release` hash confirmation.

## Explicit first-boot Spotify inspection hold (#630)

For the operator-approved forward-only `0.2.3b1 -> 0.3.0b1` upgrade,
set `NEWS_PLAYLIST_STARTUP_INSPECTION=1` **before first launch** of the new
image. The application durably writes `/data/.spotify-reconciliation-inspection.json`
**before converting existing v6-v10 state to v11**. This is a one-time
deliberate inspection mode, not an automatic production-ready upgrade.
No private /data backup is required by the owner.

The hold survives process termination, configuration edits and restart
**even when the environment variable is later removed**. During inspection,
the scheduler cannot start, wake or reconcile, the OAuth callback and
**all Admin configuration/provider POST operations** are denied with HTTP 423,
and automatic pending provisioning finalization is deferred. The
`POST /admin/login` and `POST /admin/logout` operations are allowed through
their existing credential/CSRF/session validation **solely to enable authenticated
read-only inspection** after a restart. GET status/Admin/diagnostics remain
usable. The HTTP healthcheck still answers `status: ok` for container liveness
but includes `spotify_reconciliation: inspection_held`; a green Docker
healthcheck is **not** permission to sync Spotify. The public and Admin
status pages show an explicit inspection warning.

After independently inspecting the four original Spotify destinations, order,
radio detector identifiers, source selection, retention/duration settings and
any unknown pending provider writes, **stop** the service and run:

```sh
news-playlist inspection-status --data-dir /data
news-playlist inspection-release --data-dir /data \
  --state-sha256 <the-exact-64-character-value-from-inspection-status> \
  --confirm I-REVIEWED-V11-ENABLE-SPOTIFY-WRITES
```

The second command checks exact current canonical v11 bytes under the shared
state lock and records an atomic private release. If the state has changed
since inspection, re-check it; there is no override. Then remove the environment
setting (or set it to `0`) and perform a **normal restart**. Releasing the
marker does not wake a running held process. A future explicit `=1` request
engages a new persistent hold. The CLI does not perform Spotify I/O.
This gate is not a fence for a previously dispatched Spotify HTTP request;
an ambiguous in-flight write remains a separate #421 hard stop.

This work does not authorize production activation. The ZIP v2 Admin workflow
exists separately but does not solve #633 overlay source promotion or #421.

## ZIP v2 offline import/export (#638) — Admin enabled, release still gated

The v2 codec is now independently exportable, inspectable **and locally restorable**
in a fresh v11 installation, using explicit internal APIs:
`PlaylistExportService.export(..., version=2)`,
`inspect_playlist_bundle_v2`,
`PlaylistImportService.preview_v2(...)` and
`PlaylistImportService.apply_v2(..., fingerprint)`.
Admin provides explicit ZIP v2 export and authenticated, CSRF-protected
read-only preview and confirmed offline apply. Its 2 MiB upload size limit
is enforced in the HTTP, multipart and session layers; ZIP v1 remains limited
to 1 MiB. Distinct staged preview kinds prevent cross-version replay.
A ZIP v2 cannot silently fall through into v1 import. **No Spotify writes,
destination recreation or automatic activation** are part of these APIs.

A v2 archive includes the selected playlist projection and a distinct,
canonical `template.json` owner template, plus the union of all current,
template-default and exception-referenced sources. The original template
preserves inactive duration selectors, microseconds, DST fold, source-order
semantics, specialized parser/filter identifiers and its own default policies.
The current projection retains its own selected source IDs, enabled/hidden
state where applicable, duration/retention policy and cover.
Both template artwork and current artwork are exported by content-addressed
JPEG digests with their independent attribution, even when the images differ.

The decoder validates strict ZIP envelope metadata, exact entry membership,
total and per-file bounds (2 MiB for v2), canonical JSON, digest and size of
every payload, JPEG contents, complete source closure and template policy.
Unsupported source capabilities block the entire import, never degrade to a
generic detector.

`preview_v2` is readonly and computes the prospective owner source IDs and
template ID. It **reuses identical sources already owned by the active v11
catalog**, but blocks altered definitions, overlay-only historical matches
and pending provisioning. Audited overlay promotion (#633) remains pending.
The preview fingerprint
covers the complete v11 authority bytes and pending intent, so any intervening
configuration edit forces a fresh preview.

`apply_v2` verifies the fingerprint under the configuration lock, validates
the **complete owner inventory and managed overlay together in memory**,
durably installs both JPEGs, and commits the newly owned sources, complete
owner template and independent current local draft in **one exact-byte CAS**.
The draft stores an explicit `owner_template_id` relationship: deletion of
its referenced owner template is forbidden. An interrupted CAS may leave safe
content-addressed orphan JPEGs, but never half of the configuration. An
uncertain write uses readback and reports uncertainty if it cannot prove the
final state. The new owner-cover attribution record is optional and preserves
previous canonical v11 files unchanged.

The offline regression suite exercises **two independent clean-instance
round trips** (managed ZIP v2 → owner template + current draft → draft ZIP v2
→ another installation), plus stale previews, failure before CAS, absent
capabilities, incomplete closure and legacy ZIP rejection. A restored linked
draft's ZIP v1 export now fails closed instead of losing its original
owner-template details.

**Still NO GO for release:** The Admin ZIP v2 review and confirmation flow
is exposed, and the offline suite includes four consecutive ZIP v2 restores
from synthetic v6-v10 roots. The actual production configuration, edits to
source selection, time filtering and artwork after restart, and any explicit
existing-Spotify destination relink/activation still require supervised
acceptance. The scheduler's ambiguous remote-write gate (#421), #633 overlay
reconciliation, #631 acceptance, and #565 release criteria remain.
Do not infer Spotify safety or production readiness from offline code tests.

## ZIP v1 safety boundary retained alongside complete ZIP v2 (#638)

Managed ZIP v1 can faithfully describe the current destination selection,
but it has no separate representation of the original template's full source
closure or future-use duration exceptions. If a template exception would be
dropped because it falls below the current managed maximum or refers to a
temporarily unassigned source, export now **fails explicitly** with a ZIP v2
requirement rather than silently discarding those exception selectors. No source
or playlist is changed by this check. The existing ZIP v1 format and successful
representable exports remain unchanged.

For compatibility, a managed destination whose selected sources are a **subset
or a different order** of the original template can still export a ZIP v1
snapshot of its current selection. Such a ZIP does **not** carry omitted
template-default sources or their configuration. **Do not call it a complete
backup of the original template.** A full owner-portable source closure
still requires ZIP v2 (#638).

This remains a ZIP v1 **loss-prevention guard**. The explicit ZIP v2 codec
preserves the full editable owner template and dormant exceptions, including
policy defaults when the current managed selection differs.
Do not approve #631 or production export-recovery acceptance until the
reviewed v2 Admin flow, explicit relink and functional edit/reassignment
checks have passed on an inspected configuration.

## Dependency and risk matrix

This matrix was established before choosing the interchange representation.

| Existing contract | Verified dependency/risk | Decision and subsequent validation |
| --- | --- | --- |
| `catalog.py`: 13 sources, seven templates | Image-owned definitions remain authoritative for built-ins | Keep them intact. Export effective definitions; later examples must be independent from installed copies. |
| `models.SourceDefinition` | Includes countries and multiple languages, separate origin/scope, timezone, parser, temporal strategy, public mode and filter | Preserve every field, with canonical show identity instead of arbitrary external references. Reuse this immutable domain model for decoded sources. |
| `managed_state.effective_sources` | Applies public-mode overrides, combines/sorts custom sources and rejects show collisions | Caller supplies one effective snapshot, including disabled sources. Never export only the image defaults when local overrides exist. |
| `ManagedSource` / `InstalledSource` / `custom_source_policy.py` | Manual sources retain one language, no countries, `custom_<show>` IDs and restricted processing. Full definitions use the distinct installed representation | Explicit v8 persists complete portable v1 definitions, without widening manual intake. Source import/dedup/apply remains #549. |
| `registry.py`, `spotify/first_catalogue.py` | Universal temporal inference uses the configured temporal strategy; collection filtering is separate. Parser IDs remain compatibility contracts | Version the installed capabilities explicitly. No dynamic code, arbitrary regex, or dispatch on source identity. Keep AUTO and TITLE/PUBLIC/fallback rules intact. |
| `ManagedStateStore` | v1–v5 loads can save migrations; v6 remains v6, drafts opt into v7; save uses temp file, fsync, replace, directory fsync | Pure codec receives data, never a store/path. Future read-only export/preview cannot call mutating load paths unchanged. Apply must revalidate under the configuration lock and save the complete candidate once. |
| `managed_admin.snapshot` / provisioning | Snapshot finalizes a known pending Spotify destination; activation has a separate durable journal | Do not use this snapshot for a side-effect-free portable download/preview. Do not call activation or recovery from import. |
| `SourceAdminService.create` | Performs live inspection before saving | Do not reuse this method for local import. Reuse local validation/collision rules through a separate apply path. |
| `custom_playlist_templates.py` | Existing editable drafts, hidden states, bounded names/descriptions/sources, no duration exceptions | Reuse editor/draft lifecycle. Some managed values exceed draft limits or inherit exceptions: preserve them through a reviewed model extension or block as incompatible, never truncate. |
| `compile_engine_config` | Effective selection drops disabled assignments; policy uses managed values plus template ordering/classifications/exceptions | Export durable `ManagedPlaylist.source_ids`, including dormant assignments, together with the effective policy. Exporting the compiled object alone loses intent. |
| `engine_runtime` synchronization | Cycle gate precedes configuration lock; writes compare the current playlist contract | Preserve lock order and stale-contract checks. Source import must not alter active/pending playlists silently. |
| `CustomCoverAssetStore` / upload handlers | Bounded Pillow decode, metadata stripping, hash-addressed JPEG, no-follow access; JSON and asset writes are separate | Reuse validation/storage. Imported canonical JPEG needs byte-preserving verification, not repeated lossy recompression. Validate everything before publication of state; design recovery for prepared orphan assets. |
| v7 quarantine | Invalid drafts retained as raw JSON, dependent destinations suspended | Never export raw quarantined payloads; block only affected entities. Preserve quarantine and its deletion/reference guards on apply. |
| SQLite/history/reconciliation | `apply_source_refresh` commits rows/history/authority together; transport ambiguity and 429 have established handling | Portable work never touches episode stores, history, caches, cooldowns or reconciler. No extra Spotify calls to serialize/compare. |
| Admin HTTP | Existing authentication, bounded fields, one-use CSRF; cover upload has separate body limit | Separate authenticated download/preview/apply adapters from domain codec. Keep private/no-store responses, safe filenames and existing CSRF on POST. |

Inspection included source and managed Admin renderers/handlers, cover multipart
parser/storage, provisioning and file durability, configuration loading, catalogue
collection, managed-source/state/draft/cover tests and persistence documentation.
This review did not inspect production data; the four custom sources and four real
destinations described by the owner remain operator context, not new local evidence.

Toolchain evidence: development/CI requires Python 3.15; package metadata allows
3.14–3.15 and Ruff/mypy retain 3.14 targets. At this baseline `Dockerfile` actually
pins **3.15.1** (commit `775087e`, #538), despite the older 3.14.8 production wording
in `AGENTS.md`/#494. The deployed interpreter was not inspected. This portability
change does not alter any of those versions or claim production/container validation.

## Source JSON v1: normative contract

`portable_sources.export_sources(effective_sources, built_in_ids=...)` returns UTF-8
bytes. Pass a one-element sequence for an individual export; the same envelope
supports batches. `parse_sources(bytes)` returns immutable `PortableSource` records
containing `SourceDefinition` and informational provenance. `serialize_sources`
re-encodes decoded records without changing provenance. None accepts filesystem
paths, credentials, clients, installation state or activation destinations.

The root has **exactly** `format`, `version`, `sources`. Format is
`news-bulletin-playlist.sources`; version is the integer `1` (not a boolean/float).
All fields below are required; unknown fields are rejected at every object level.

| Source field | Contract |
| --- | --- |
| `original_id` | Original logical reference, 1–128 ASCII letters/digits/underscore/hyphen, beginning with a letter/digit. It is not destination identity or a file path. |
| `spotify_show_id` | Canonical 22-character base62 ID, checked with the shared Spotify identifier validator. No URLs/URIs or normalization guesses. |
| `display_name` | Trimmed, printable Unicode, 1–120 characters. Names are not identities. |
| `origin` | Exact `kind` (`country`/`institution`) and `code`, validated by `SourceOrigin`. `UN` remains institutional. |
| `countries` | 0–10 distinct uppercase two-letter tags; preserve operational metadata independently from origin. |
| `languages` | 1–10 distinct tags: `[a-z]{2,3}(-([A-Z]{2}\|[0-9]{3}))?`, preserving regional variants. This is the existing bounded tag subset, not full BCP 47. |
| `editorial_scope` | Existing `EditorialScope`: LOC/REG/NAT/INT/MIX. |
| `timezone` | Trimmed printable IANA key, at most 128 characters, resolvable by `ZoneInfo`; invalid/absolute/traversal keys fail. |
| `enabled` | Strict JSON boolean; disabled is preserved, not interpreted as removal. |
| `provenance` | `built_in` or `custom` at export. Untrusted informational claim, never permission to overwrite local built-ins or install privileged code. |
| `processing` | Exact `parser`, `temporal_strategy`, `public_release_mode`, `collection_filter`. See capabilities below. |

Each capability is an exact object `{"id": "…", "version": 1, "parameters": {}}`.
`collection_filter` can instead be `null`. Versioned parameters provide a safe
extension point for future declarative rules from #450; **v1 currently accepts only
empty parameters**. Unknown IDs, positive unsupported versions and nonempty
parameters raise `UnsupportedSourceCapability`; malformed types raise
`PortableSourceError`. A later preview can report incompatibility and must prevent
installation/activation. This decoder fails the whole document, not a partial batch.

The explicit portable v1 capability set is:

- Parsers: `ser`, `rne`, `ondacero`, `cnn`, `cope`, `rfi_journal_monde`, `rmf_fakty`,
  `release_date_title`. They must also exist in the installed registry.
- Temporal: `auto`, `full_datetime`, `clock_catalogue_day`,
  `partial_date_catalogue_day`, `explicit_utc`, `disabled`.
- Public release: `instant`, `wall_time`, `disabled`.
- Collection filter: `un_news_es_minutes`, also checked against the registry.

Capability versions identify compatibility semantics, not frozen implementation
bytes. Bug fixes can preserve v1; incompatible semantics require a new capability
version and explicit migration/review. Adding a registry entry alone does not
authorize interchange. No imported value is evaluated or used as an import path.
Parser compatibility, chronology and editorial selection remain separate.

Example processing object (SER):

```json
{
  "parser": {"id": "ser", "version": 1, "parameters": {}},
  "temporal_strategy": {"id": "full_datetime", "version": 1, "parameters": {}},
  "public_release_mode": {"id": "instant", "version": 1, "parameters": {}},
  "collection_filter": null
}
```

Bounds: 256 KiB per document, 1–100 sources, 10 country/language tags per source.
Duplicate JSON keys, repeated logical IDs or show IDs (even identical definitions),
non-finite numbers, malformed/truncated UTF-8/JSON and unsupported versions fail
closed. Encoder and decoder share field validation. Errors do not include supplied
values, keys or underlying parser messages. Export uses explicit fields, never
generic dataclass/state serialization. Additional external-reference kinds are
rejected rather than silently omitted or leaked.

Canonical output has sorted JSON keys, two-space indentation, UTF-8, a terminal
newline and sources sorted by show ID then logical ID. No timestamps or host IDs
make identical exports differ. Classification order is preserved. The current API
does not install anything, so repeated decoding proves serialization stability,
**not yet installation idempotence**.

## Authenticated Admin downloads (#547)

On `/admin/sources`, **Export source** accompanies each source's existing actions,
and **Export all sources** downloads the full effective set, including disabled
sources. These configuration downloads are separate from **Export all audits**,
which performs provider-backed diagnostic work.

- GET `/admin/sources/export.json` downloads `sources-v1.json`.
- GET `/admin/sources/export.json?source_id=ser` downloads `source-ser-v1.json`.
- Existing Admin session and transport checks apply before reading configuration.
  GET does not consume a mutation CSRF token; no JavaScript or Spotify connection
  is needed. Responses use `application/json`, attachment disposition, `no-store`
  and the existing security headers. Filenames contain only a bounded safe ID.
- Query length is limited to 512 characters and at most one `source_id` field.
  Empty, duplicate, malformed or unknown parameters/unsafe IDs return 400; unknown
  configured source IDs return 404. No query selects all sources.
- An empty catalogue/state shows an explanation instead of the batch link; a direct
  batch download returns 409. Codec v1's nonempty requirement remains unchanged.
  Corrupt/unreadable state or codec incompatibility returns a fixed sanitized 500
  response, with no attachment or partial JSON. Missing synchronization returns 503.

`source_admin.export_source_configuration` holds the existing configuration lock
while calling `ManagedStateStore.load_readonly()` exactly once and constructing
immutable effective definitions. It then calls the existing v1 codec. The read-only
loader shares path/symlink checks, duplicate-key handling and the legacy parser with
`load()`, but never saves; older compatible state is upgraded only in memory. Normal
`load()` still persists its existing legacy migrations. No cycle gate is acquired,
so this path never reverses the cycle-gate → configuration-lock order.

The handler supplies the managed configuration store/catalogue and synchronization
directly. Without an OAuth configuration, the runtime has neither source nor managed
Admin services; the download instead reads the same fixed managed-state path under
`data_dir` using the built-in catalogue. Constructing that store does not touch disk.
The download endpoint therefore also works without either Spotify-backed service.

Downloads bypass ordinary service snapshots, provisioning recovery, engine wake,
OAuth, provider clients, SQLite, diagnostics and request metrics. The existing Sources
page's provisioning-aware lifecycle is unchanged; this read-only guarantee concerns
the new download endpoint. Tests compare every synthetic persistent file before/after
and prohibit the operational calls above, including across legacy and failure paths.

## Source import preview and apply (#549)

Source identity is the canonical show ID. Compare full configuration independently
of `original_id` and export provenance. Same show and same config with a different
logical ID means **reuse**, returning an original-to-local mapping. Same logical ID
and identical config is **identical/no-op**. Missing show means **create**. Any
different metadata, enabled state, timezone or processing contract means
**conflict**, with an explicit keep-local/cancel decision; replacement would require
a separately guarded decision. Unknown capabilities mean **unsupported**. A batch
containing duplicate definitions is invalid, not an implicit conflict resolution.

`SourceImportService` separates domain planning/apply from the HTTP adapters and
has no provider, OAuth, episode store or scheduler dependency. Preview inspects the
original bounded document through `inspect_sources()` (see below), then captures the entire
managed configuration, effective definitions, catalogue and pending provision under
`ConfigurationSynchronization`, using `load_readonly()` and the read-only provision
journal loader. It does not call any mutating/service snapshot.

Rows are sorted by canonical show ID. For missing shows, local IDs are always
`custom_<show>` (independent of foreign original IDs), with the first free `_2`,
`_3`, … suffix when that local ID is already occupied by another show. For known
shows, compare every `SourceDefinition` field except logical ID, using the IANA key
for timezone and preserving country/language order. Foreign provenance never grants
permission. Conflicts support only **keep local** or **cancel**; no replacement.
Well-formed unsupported capabilities appear as inert `unsupported` rows. They never
participate in reuse or keep-local decisions, even when their show already exists.
The presence of any unsupported row blocks apply for the entire document.

Apply reloads/replans under the same configuration lock and compares a SHA256
fingerprint of the immutable full state, effective definitions, image catalogue
and pending provision with the preview snapshot. Any configuration/reference or
provision change requires a new preview (409). This uses the existing process-local
configuration synchronization and lock order; no cycle gate or provider lock is
acquired. Every conflict requires a deliberate keep-local choice for that row;
extra or missing choices cannot authorize creation.

New definitions use `InstalledSource.from_definition()` with their allocated local
IDs. Validate the complete sorted candidate with managed-state serialization and
engine compilation; pending source/template references and at least one enabled
pending source must also remain valid. No existing enable/disable setting or
assignment changes, so no disable transition is authorized. Save once, with explicit
v8 adoption acknowledgement when upgrading v6/v7. Existing sources, destinations,
policies, dormant assignments, drafts/quarantine, cover references and journals
remain intact. No scheduler wake, activation or playlist writes follow apply.

Reimport an unchanged document resolves the same original-to-local mapping by show
identity without any save, including in v6/v7. Keep-local-only imports are also true
no-ops. No separate alias file or recovery journal is created. If save reports an
error, read back under the lock: an exact candidate means the complete configuration
is visible (report the durability error and do not save again); exact prior state
means nothing was committed; failed/different readback means uncertain outcome.
Require a fresh preview before retry, never assert rollback after replacement.


### Preview-only compatibility inspection

`inspect_sources(bytes)` is separate from the strict installation decoder
`parse_sources()`. Both share root decoding, byte/count bounds, duplicate JSON key
rejection, exact keys/types, canonical source/show identity and metadata validators.
The inspector validates every capability shape in every row, then rejects duplicate
logical/show IDs across **all** compatible and incompatible rows. Unknown metadata
or malformed documents/capabilities still fail the whole preview (400); an earlier
unsupported capability never masks a later structural error.

Only a **well-formed** unsupported processing contract becomes a diagnostic:

| Valid shape but unavailable contract | Preview reason |
| --- | --- |
| Unknown capability ID | Unknown capability |
| Positive integer capability version other than v1 | Unsupported version |
| Nonempty parameters object | Unsupported parameters |
| Known parser/filter missing from the installed registry | Capability not installed |

Each diagnostic carries a fixed category (Parser, Temporal strategy, Public release
policy or Collection filter) and fixed reason; raw imported capability IDs/parameters
are not interpolated into messages. Multiple incompatible categories per source are
reported in a stable order. Metadata, including a printable name and canonical IDs,
is fully validated even for an unsupported row. Missing capability fields, invalid
IDs, nonpositive/noninteger versions and parameters of the wrong type remain errors,
not unsupported rows. Collection filter `null` remains the supported no-filter case.

Compatible inspection records retain the existing `PortableSource` shape and full
strict validation. An `UnsupportedPortableSource` contains **only** original ID,
name, canonical show ID and diagnostics. It never constructs a `SourceDefinition`,
is not a runtime source and has no local installation mapping. It is not a relaxed
configuration format or permission to execute a capability.

Preview returns HTTP 200 with all rows sorted by show ID, preserving create,
reuse/identical and conflict results for compatible sources alongside unsupported
rows. Names/IDs/diagnostics are HTML-escaped. An unsupported row offers no keep-local
control. A mixed batch shows the entire comparison but prepares no candidate,
installs nothing and hides Apply/v8-adoption controls. Cancellation still works.
The session continues to retain the exact original document and configuration
fingerprint under the same bounded expiry/security rules.

Server enforcement is independent of that presentation: **Apply always calls the
unchanged strict `parse_sources()` contract on the session's original bytes** before
reading configuration or saving. Unsupported documents fail with 422, including
forged confirmations, keep-local decisions, mixed batches and existing-show matches.
No partial installation, no save, no v8 adoption and no state/provider/scheduler
side effects occur. `export_sources()` and `serialize_sources()` remain strict;
inspection diagnostics are not a configuration serialization API.

### Admin source import flow

- `/admin/sources` links **Import sources** to GET `/admin/sources/import`.
- POST `/admin/sources/import/preview` accepts exactly one JSON `document` file and
  a one-use CSRF field in multipart form data. Cap HTTP input at 256 KiB + 8192 bytes
  of framing, then cap the document at 256 KiB / 100 sources with the existing
  shared document validators. A well-formed unsupported capability is a visible
  preview diagnosis (200), while direct apply remains rejected (422). Reject
  missing/duplicate length/type headers, transfer encoding, malformed
  framing, extra/duplicate fields, unsupported transfer/MIME types and truncation.
  Filenames never become paths or get written to disk.
- The preview displays every imported definition, comparisons/differences and
  deterministic original-to-local IDs. It installs nothing. New v8 adopters see
  an explicit compatibility/backup warning; portable JSON is not a production backup.
- Keep one exact upload + fingerprint + random preview reference per authenticated
  session. At most eight previews per credential manager (at most 2 MiB raw JSON),
  each expiring after 10 minutes, with replacement/logout/session expiry cleanup.
  Capacity exhaustion returns 503 with guidance to cancel a preview or retry;
  malformed documents retain their validation errors. Pending documents never enter
  logs, files, diagnostics or client hidden fields.
- POST `/admin/sources/import/apply` uses the existing 4 KiB text form, one-use CSRF,
  the session-bound preview reference, per-conflict decisions, explicit confirmation
  and (when needed) v8 acknowledgement. Both session and document must match. The
  preview is consumed once; replay, expiry, stale or foreign references require a
  new preview. Indexed decisions fit the existing form limit for 100 sources.
- Cancellation is a separate authenticated CSRF form, without a state save.
  Results list created/reused IDs. Existing security/transport checks, escaped
  server-rendered HTML and private `no-store` responses apply. This works without
  Spotify/OAuth-backed Admin services.

The existing Sources overview may still use provisioning-aware snapshots for its
ordinary lifecycle; the dedicated upload/preview/apply routes bypass that behavior.
Tests forbid provider/OAuth/SQLite/scheduler operations and compare synthetic files
before/after previews and no-ops, including pending provisioning and quarantine.

The legacy manual-source model cannot persist all portable v1 definitions. The
#548 implementation chooses option 3 below through explicit v8 installed-source
persistence; #549 builds the explicit importer on it. Options considered:

1. Replace specialized capabilities with generic ones: rejected, lossy.
2. Expand only the parser allowlist: insufficient; it still loses countries/multiple
   languages and does not separate manual intake from reviewed capability support.
3. **Recommended:** extend/version installed-source persistence to represent the
   complete domain definition, using the explicit capability contract; migrate
   existing custom records losslessly. Keep ordinary manual intake policy distinct.
   Implemented below. Unknown capabilities fail closed without rewriting state.
   No new source-specific branching.

## Installed-source persistence (#548)

`InstalledSource.from_definition(SourceDefinition)` validates a complete definition
through the existing portable v1 encoder/decoder and returns immutable domain data.
`source_definition()` reconstructs the exact runtime definition. Neither operation
reads files, calls Spotify, installs a source, resolves conflicts or activates a
playlist. `InstalledSource` extends `ManagedSource` so existing reference/lifecycle
code can handle both without parallel source lists in the runtime model.

The complete ordered `languages` and `countries` tuples are preserved (countries
may be empty). The inherited `language` is a primary-language alias for the existing
Admin editor and must equal `languages[0]`; it is not serialized redundantly.
Metadata editing changes that primary language while preserving additional languages,
countries and processing. A duplicate resulting language is rejected. Parser,
filter, identity and timezone remain immutable in that editor. Existing manual
sources keep their previous representation and validation unchanged.

### Explicit state schema v8

Schema v8 retains all v7 root fields, with these source collections:

- `sources`: unchanged legacy/manual source records, still restricted by
  `custom_source_policy` and deterministic `custom_<show>` identity.
- `installed_sources`: a complete **portable source JSON v1 document**, or `null`
  when there are no full installed records. Its `format`, `version`, capability
  versions and empty v1 parameters use exactly the existing interchange contract.
  It inherits the 100-source and 256 KiB envelope bounds. Unsupported IDs/versions,
  removed registry capabilities and malformed records reject the entire state.

There is no second import schema. The envelope is embedded as JSON, not as an
escaped string. On disk, installed definitions have local `custom` informational
provenance; imported/built-in provenance never grants privileges. `ManagedState.sources`
combines both representations deterministically by logical ID in memory. Duplicate
logical/show IDs across the two collections fail closed. Existing collisions with
the image-owned catalogue are still rejected: this PR does not replace built-ins.
An optional catalogue dependency on parsing/serialization/storage permits isolated
tests of all 13 original definitions without changing production defaults.

Writing v8 requires a deliberate domain operation to construct a candidate with
`schema_version=INSTALLED_SOURCES_SCHEMA_VERSION` and save it. Supplying an
`InstalledSource` in v6/v7 is rejected before writing. No Admin form in #548 opts
into v8. The #549 import confirmation is the explicit Admin operation that may opt
into v8 when adding new sources. Ordinary reads, downloads, metadata saves and draft
creation never upgrade an existing v6/v7 file to v8. Import apply revalidates the entire
candidate under the configuration lock before its single save.

Once explicitly v8, ordinary operations retain v8, including creation of a new
custom playlist draft. No implicit downgrade occurs when its last installed source
is removed. Source assignments (including dormant ones), destinations, duration and
retention settings, overrides, uploaded-cover IDs, drafts and quarantined raw data
retain existing semantics. The provisioning journal is separate and untouched by
source serialization/load/save. SQLite, OAuth and history are outside this change.

| Stored state | Read / ordinary save with this implementation | Rollback |
| --- | --- | --- |
| v1–v5 | Existing `load()` migrations to v6 remain; `load_readonly()` upgrades only in memory | Existing compatibility contract |
| v6 | Remains v6; creating a first draft still explicitly opts into v7 | A compatible v6 reader can read it |
| v7 | Remains v7 | A compatible v7 reader can read it |
| v8 | Read/load/export do not write; ordinary mutations keep v8 | Old images reject v8; restore a matching pre-v8 data snapshot and compatible image |

Before any future explicit v8 adoption, take an installation backup. Portable exports
are not rollback backups. Do not edit a version number to downgrade: that would lose
installed definitions and references. No automatic production migration is included.

The existing temp-file → file fsync → atomic replace → directory fsync save protocol
is unchanged. Failure before replacement preserves old bytes and removes the temp
file. Failure after replacement can report an ambiguous durability outcome; recovery
must read back the complete state, not promise rollback. Tests exercise both points,
legacy byte preservation, pending journal/quarantine/reference preservation, existing
HTTP edits/downloads, and real chronology/filter decisions with synthetic catalogues
for SER, RNE, CNN, RFI, RMF, ONU minutes and the generic custom parser. Network,
OAuth and real Spotify calls are prohibited in the new domain tests.

## Persisted historical cover assets (#633 — partial)

The forward-only v11 conversion preserves inherited bundled cover JPEG **bytes**
and exact attribution in a /data-owned, hash-verified inventory before the
irreversible authority marker is written. The original cover IDs remain stable;
PortableCoverLoader, Admin cover previews and explicit cover synchronization
prefer these persistent copies, even when future image bundles remove old JPEGs.
This does not regenerate images, modify provider artwork or create destinations.
Incomplete or corrupt persisted copies must fail rather than silently fall back.

References to pre-existing `uploaded_<digest>` artwork remain unchanged and
are not copied or required to exist for an unused historical draft. Uploaded
artwork already belongs to `/data/custom-covers`; a missing historical draft
asset remains missing rather than silently being replaced.

This addresses **only the cover resource** subproblem of #633. Historic source
and template definitions are persisted and now feed the active catalog,
including source order; full reference-safe owner CRUD, legitimate post-migration
mutations and ZIP v2 acceptance on real installation data remain release
blockers. These covers
do not back up OAuth, SQLite or Spotify state.

## Portable playlist ZIP v1 (#550)

Admin managed-playlist and local-draft cards offer **Prepare portable export identity**
until that object has an identity, then **Export portable ZIP**. Preparation opens
an authenticated confirmation page; it is not a download side effect. Downloads
are authenticated `GET /admin/playlists/export.zip?kind=managed|draft&id=<local-id>`.
Preparation uses a separate `GET`/`POST /admin/playlists/portable/prepare`.

### Persisted identity and schema v9

Each managed playlist and local draft has its own nullable `portable_id`, a canonical
lowercase UUIDv4. A draft and its managed destination are separately editable objects
and therefore have distinct identities. Names, template IDs and Spotify destination
IDs do not determine identity. UUIDs are generated with OS randomness and checked
against other accepted local objects. Normal edits retain identity. #551 preserves an imported UUID and compares effective content; matching names do not authorize merging.
Quarantined drafts remain raw, are not exported, and cannot bypass UUID uniqueness
when repaired. Identity uniqueness is enforced across all accepted managed/draft records.

Schema **v9** explicitly extends v8: every managed playlist and valid local draft
record requires a `portable_id` key (`null` means not prepared). All v8 root fields,
installed sources, overrides, destinations, quarantines and pending-provision behavior
are preserved. No sidecar mapping exists. Readers accept v6/v7/v8 unchanged; ordinary
reads, startup, source downloads, playlist downloads and ordinary legacy saves never
adopt v9. Legacy export without identity fails with an explanation.

Explicit identity preparation may initially adopt v9. The identity preparation
form requires one-use CSRF, a current configuration/catalog/target fingerprint,
confirmation and (for states below v9) a separate v9 compatibility acknowledgement.
Under the configuration lock, identity preparation re-reads, validates the complete
candidate and saves once using the existing atomic protocol. Save errors trigger
readback: confirmed new state is reported as committed, confirmed old state as
unchanged, otherwise outcome is uncertain; there is no blind retry. Pending
provisioning is never finalized by preparation/export.

Playlist import has its own session-bound form and requires explicit adoption of
v10 for states below v10 before creating an imported draft. Its separate validation,
CSRF, fingerprint, confirmation and compatibility rules are documented in the
**Playlist ZIP import as local drafts (#551)** section below.
Once v9 is adopted, creation of a new local draft or finalization of an explicitly
requested managed destination gives that new object a UUID; existing unprepared
objects still need preparation. Retrying known provisioning preserves the saved UUID.
Source imports and all ordinary mutations retain v9 without downgrade.

| On-disk schema | Read/download behavior | Explicit preparation | Rollback |
| --- | --- | --- | --- |
| v6/v7/v8 | Read-only, no identity generation; unprepared ZIP blocked | Confirmed operation writes v9 | Older images retain their original schema support until adoption |
| v9 | Identity preserved, download never writes | Fill only the selected missing identity; prepared objects are no-ops | Pre-v9 images reject v9; restore a matching complete backup and compatible image |

Take an operator-managed complete backup before adoption. Do not edit the schema
number to roll back. A portable JSON/ZIP is **not** a production backup. This feature
does not copy or migrate any real production data in a development session.

### Exact archive contract

Exactly four entries, in this order (no directories, extra fields or archive comment):

1. `manifest.json`: canonical UTF-8 JSON, sorted keys, two-space indentation, final newline.
2. `manifest.sha256`: lowercase SHA256 of the exact manifest bytes and a final newline.
3. `sources.json`: the existing strict portable sources JSON v1, without modification.
4. `covers/<sha256>.jpg`: the exact selected local JPEG bytes, addressed by SHA256.

ZIP uses stored entries (no compression), fixed 1980-01-01 timestamps, Unix regular
file mode 0600, no ZIP64 and deterministic metadata. The whole archive is built and
validated in bounded memory before a successful attachment response. Limits: 1 MiB
archive, 256 KiB manifest, existing 256 KiB/100-source codec limits, 192 KiB JPEG,
4096-pixel dimensions and 16 million decoded pixels. There are exactly four files.
The current `custom_default` is a 1000-pixel JPEG. Earlier exports may contain the
192-pixel version. Each export preserves the selected file byte for byte.
Integrity digests detect corruption; they do not authenticate authorship.

The manifest has exactly these top-level keys:

- `format`: `news-bulletin-playlist.playlist`; `version`: integer `1`.
- `playlist`: the fields listed below.
- `files`: descriptors `{size, sha256}` for `sources.json` and the cover path.

`playlist` contains:

- `portable_id`, informational `original_id`, `kind` (`managed` or `draft`).
- Exact `display_name`, `description` and observational `configuration` with
  `{enabled: boolean|null, hidden: boolean|null}`. Managed objects have `hidden: null`;
  drafts have `enabled: null`. These flags are not activation instructions.
- Ordered `countries`, `languages`, durable ordered `source_ids`, and `ordering`
  (`edition_at_desc`). Source definitions themselves follow source-v1 canonical order.
- Exact integer `retention_hours`, `max_episodes`, and `duration_policy` containing
  `min_seconds`, `max_seconds`, `exceptions`.
- Each duration exception has `id`, `source_id`, `edition_local_time` as
  `HH:MM:SS.ffffff`, `edition_fold` (0/1), and exact `max_seconds`.
- `cover` contains `original_id`, `origin` (`bundled`/`uploaded`), `path`, `media_type`
  (`image/jpeg`), `size`, `sha256`, and `attribution` with `credit`, `license`,
  `provenance`, `reference`. Unknown credit/license/reference is JSON null.

Managed objects combine their exact saved name/description/cover/assignment/policy
with template geography, languages, ordering and applicable duration exceptions.
An exception applies when its source remains durably assigned (including disabled
sources) and its ceiling exceeds the managed base ceiling, as in runtime policy.
Drafts retain all local fields, including hidden status. Ordinary manual drafts export an empty exception list; imported v10 drafts
export their exact stored exceptions. Exports do not use compiled
membership, which would drop disabled assignments.

Logical IDs are bounded source-v1-style identifiers (128 characters). Text limits
are 4096 Unicode characters for names and 65536 for descriptions; policy integers
are bounded by signed 64-bit maximum; geography/language lists and exceptions by 100.
These export bounds deliberately exceed editor limits. Values that cannot be represented
are rejected with a safe explanation, never truncated. Empty assignment exports are
rejected because source v1 requires at least one definition. #551 uses explicit v10 draft representation for legacy policies and exceptions;
it rejects unrepresentable values rather than rounding seconds, truncating values
or dropping exceptions to fit an editor.

All assigned definitions come from `effective_sources()`, including overrides,
installed specialized capabilities, manual definitions and disabled sources. The
existing strict source codec validates the closure with one definition per canonical
Spotify show ID; any missing reference/capability or ambiguous duplicate fails closed.
Original source IDs remain in the manifest and source document for future mapping.

Bundled covers are allowlisted and opened locally with no-follow, nonblocking,
regular-file checks and bounded reads; uploads use `CustomCoverAssetStore` integrity
checks. JPEG decoding is bounded and never recompresses or downloads artwork.
Missing/corrupt/unsafe assets block export, without fallback to a different cover.
Available curated SVG-master provenance is recorded with a documentation reference;
uploaded/default rights are not invented. Software MIT is not an artwork license.

Downloads and confirmation GETs use `load_readonly()` under
`ConfigurationSynchronization`, without provider-backed Admin snapshots, OAuth,
Spotify, SQLite, scheduler wake or provisioning finalization. Responses are private,
no-store, have safe UUID-based filenames and existing security headers. They contain
no destinations, credentials, operational history, journals, diagnostics or host paths.

## Playlist ZIP import as local drafts (#551)

Admin **My playlists → Import playlist ZIP** opens the authenticated upload form.
Submit the ZIP exported by #550, review the playlist/UUID, complete metadata, ordered
assignments, source definitions, original→local mappings, differences, cover integrity
and expected result. Every source conflict requires **Keep local** or cancellation.
The effective comparison uses those local configurations and mapped IDs. Unsupported
capabilities show inert diagnostics and block the entire document, including forged
Apply requests. No existing source or playlist is overwritten.

Endpoints: GET `/admin/playlists/import`, POST `/admin/playlists/import/preview`,
POST `/admin/playlists/import/apply`. Upload is bounded to 1 MiB plus 8192 bytes of
multipart framing. The existing multipart parser and source-row renderer are shared.
Each upload is held only in the authenticated session, bound to a random preview ID,
the exact immutable bytes, document kind, expiry (10 minutes), configuration/catalogue
and pending-provision fingerprint. Source and playlist previews share one slot per
session and eight slots globally per credential manager (at most 8 MiB of document
bytes). They cannot be consumed through each other's endpoints. Authentication,
secure transport, single-use session CSRF, no-store/security headers, strict field
validation and HTML escaping apply. Cancel/Apply consume the staged document;
expired, replayed, cross-session and stale confirmations require another preview.
No files, migrations, provider activity, SQLite or scheduler operations occur in preview.

### Validation of the existing v1 package

The reader never extracts archive paths. It accepts exactly the four ordered entries
and the normalized stored (uncompressed) ZIP metadata produced by #550: single disk,
no ZIP64, comments, extras, encryption, data descriptors, prefixes, trailing data,
symlinks, directories, duplicate/extra names or unsupported flags/versions/modes.
Central and local headers, offsets, CRC, sizes and filename bytes must agree. Normalized
fixed dates, Unix regular-file mode 0600 and version 20 are required. Compression
ratio is exactly 1; other compression methods are rejected before decompression, so
compressed bombs are not expanded. Reads enforce per-entry and cumulative bounds
before consuming bytes: 256 KiB manifest, 65-byte manifest digest, 256 KiB sources,
192 KiB JPEG, 1 MiB archive/expanded budget. Zero/oversized entries are rejected.

Manifest JSON is strict UTF-8 with duplicate keys/nonfinite numbers forbidden and
exact fields/types/versions at every level. UUIDv4, policy bounds, ordered tags,
assignments, exception selectors/folds and exact source closure are checked. Image
path/digest/size, embedded file descriptors and the exact manifest SHA256 must agree.
Source inspection retains strict source-v1 shapes and metadata; only well-formed
unsupported capabilities become blocked diagnostic rows. Apply also invokes the
strict source decoder under the configuration lock. JPEG validation shares the
exporter's bounded decode (192 KiB, dimensions at most 4096 and 16 million pixels)
and preserves the archived bytes, including the historical 192-pixel `custom_default`.
Hashes prove integrity, never authorship or artwork redistribution permission.

### Explicit schema v10: complete imported drafts

v9 cannot represent provenance or duration exceptions without silently changing its
format. **v10** explicitly adds two required local-template keys:

- `portable_metadata`: null for ordinary manual drafts; otherwise a bounded inert
  JSON string containing the original logical ID, kind, observational enabled/hidden,
  original cover ID/origin/SHA256 and `{credit, license, provenance, reference}`.
  Unknown rights stay null. No provenance value authorizes activation or executable code.
- `duration_exceptions`: an array using the existing v1 exception fields, including
  source ID, exact local time/microseconds, fold and maximum seconds.

Imported drafts retain the package UUID; the local logical ID is deterministically
`custom_<uuid-without-hyphens>` with collision suffixes when necessary. Valid draft
and managed UUIDs must be globally unique. UUIDs recorded in quarantined raw drafts
are reserved too: repair those drafts before importing a colliding identity.
Unknown UUID creates a new draft. Existing UUID plus identical normalized effective
content is a no-op **without state or artwork writes**, including a matching prepared
v9 draft. Differences produce a blocked UUID conflict. A managed UUID blocks draft
creation regardless of display name. Equal names with distinct UUIDs are independent.

Exception comparison explicitly includes the DST fold flag; Python time equality
alone ignores that flag. Readback compares serialized configuration, including typed
raw quarantine values, rather than relying on dataclass equality.

Comparison preserves ordered mapped source IDs, metadata, regions/languages, exact
policies/exceptions, hidden status, JPEG bytes and current attribution. Foreign local
IDs and observational origin kind/enabled are provenance rather than operational
identity. Source definitions are compared by the existing show-identity planner;
keep-local decisions are explicit even on a reuse-only no-op. A managed export's
`enabled` is recorded only in origin metadata; the recipient is an unactivated draft
with hidden false. A draft export retains its hidden flag. Original observations
remain visible in the editor and do not change when editing the new draft.

Imported drafts accept the existing v1 bounds instead of editor truncation: 4096 name
characters, 65536 description characters, 100 sources/regions/languages/exceptions,
positive signed-64-bit retention/episode/max-duration values and exact nonnegative
minimum seconds. Source-v1 bounds remain unchanged. Artwork attribution is bounded
at 8192 characters per field and 64 KiB encoded provenance overall; unsupported
provenance or noncanonical/invalid text is rejected, never discarded. Ordinary manual
draft creation/validation retains its original narrower limits.

The imported-draft editor protects initial textarea newlines and preserves original
name/description bytes when only browser newline normalization differs. Actual text
edits use LF line endings; untouched values (including CR/CRLF) remain exact.
It uses exact second fields, ordered source IDs and strictly
validated JSON duration exceptions (no expressions, regex or code). It preserves
exceptions unless explicitly edited; removing a referenced source without adjusting
its exception fails validation. Large imported text/policy values stay editable via
a separate authenticated/CSRF/stale-target checked local route,
POST `/admin/playlists/imported/update`, bounded to 2 MiB. The result links to
GET `/admin/playlists/imported/edit?id=<local-id>`, a dedicated read-only editor
that also works when no OAuth/provider-backed Admin services are configured. Origin observations and
attribution are displayed as escaped inert text. Original attribution is reused on
re-export only while the JPEG digest matches; replacing artwork retains the original
provenance record but derives current artwork attribution from the selected asset.

**An imported ZIP creates only a local draft; Spotify is unchanged at import time.**
A separate authenticated and CSRF-protected action can explicitly create a **NEW**
Spotify playlist after confirming it will not relink or overwrite the original
destination. The selected saved draft's name, description, source order, exact
duration seconds and cover must match the activation request, with normal
Spotify limits enforced before any provisioning journal or provider request.
The existing durable creation journal prevents blind retries after ambiguous
Spotify writes; cover upload follows durable destination persistence. Policy
exceptions remain attached to the validated imported template. ZIP metadata
is observational only: the original destination ID is not trusted or restored.
Existing-destination **relinking** separately requires manual canonical Spotify
ID entry, explicit confirmation, and read-only verification of the current
Spotify account, owner, ID and exact playlist name. Duplicate destinations,
including paused ones, and pending provisioning are rejected. The recovered
local destination is PAUSED, without remote Spotify creation or modification;
the operator must resume it separately. ZIP metadata grants no remote ID.
Imported large historical values incompatible with Spotify creation are rejected
clearly, not truncated or silently altered to fit the activation limits.

| On-disk schema | Reads/preview/no-op | Confirmed creation import | Rollback |
| --- | --- | --- | --- |
| v6/v7/v8 | Unchanged, no UUID migration | Explicit acknowledgement adopts v10 including v9 identity | Restore a matching complete backup for an older image |
| v9 | Unchanged; identical existing draft remains v9 | Explicit acknowledgement adopts v10 | Pre-v10 images cannot read v10 |
| v10 | Remains v10 across all ordinary mutations, source imports and identity preparation | No downgrade; full imported-draft representation | Requires an image supporting v10 or compatible complete backup restoration |

v10 is not written by startup, reads, previews, exports or ordinary legacy editing.
The operator must explicitly acknowledge v10/backup compatibility during the first
new-draft import. Root fields, managed destinations, existing sources/overrides,
quarantines, unrelated drafts and pending-provision journals remain intact.

### Coordinated visibility, durability and recovery

Pure source planning and candidate validation from #549 are reused; source Apply is
never called. Under `ConfigurationSynchronization`, Apply fully validates the original
ZIP again, loads state read-only and the pending journal without finalizing it,
checks the fingerprint, recalculates mappings/conflicts/UUID comparison, constructs
and validates the complete candidate with sources and draft, then prepares artwork.
Existing source/show conflicts are never resolved by silent replacement.

`CustomCoverAssetStore.install_canonical()` verifies exact JPEG bytes, writes a private
exclusive temporary file and fsyncs it, then uses a no-overwrite hard link into the
content-addressed namespace. Existing assets must pass no-follow/nonblocking regular-file,
bounded hash/content checks and match byte for byte; corrupt/symlink/nonregular
objects block import without overwriting them. File/directory/parent fsync precede
state publication. The owned temporary name is removed; preexisting assets are not
deleted. Built-in artwork from another image always becomes an uploaded hash-addressed
local asset, independent of recipient bundled resources.

Only after asset preparation does **one** `ManagedStateStore.save()` publish sources,
draft, UUID and asset reference atomically. Managed JSON is the visibility point.
Pre-replace state errors preserve the previous JSON. Post-replace/chmod/directory-fsync
errors trigger readback: exact candidate means complete state present with a durability
warning, exact old state means not committed, failed/different readback means uncertain.
There is no blind retry or claim of full rollback after replacement. Storage health
must be checked when durability is uncertain.

A crash before JSON commit can leave a safe content-addressed orphan; retries verify,
reuse and sync it before referencing it. A committed import repeats as a no-op after
restart. No second journal is needed. Crash-left private temporary files and unrelated
orphans are ignored by readers; this feature performs no automatic garbage collection.
Operator cleanup requires separately identifying unreferenced assets/staging files
from a complete consistent state/backup, never deleting assets merely because import
failed. Damaged preexisting assets require explicit operator repair, not silent overwrite.

No Spotify destinations, OAuth state, episode histories, SQLite, scheduler or live
provisioning are mutated. Tests use independent synthetic installations and fake
catalogue clients, including specialized chronology/filter decisions after remapping.
No clean-default migration, default removal or deployment is implemented here.

## Historical clean-image design proposal (implemented differently in v11)

The following proposal table and review sequence predate the accepted **forward-only v11** decision. They are retained for design provenance, **not** as instructions to select a migration, restore a prior image, or defer the now-integrated optional-preset work. The active v11 behavior is documented in the following fresh-install examples sections and in [v11 beta acceptance](BETA_V11_ACCEPTANCE.md).

Separate engine capabilities, available source examples, installed sources,
available playlist examples, user drafts and managed Spotify destinations.
Installed definitions must not change when an image updates/removes an example.
Do not remove built-ins before import/export and isolated acceptance work.

| Installation | Proposed behavior |
| --- | --- |
| Truly fresh, independent empty data root | No implicitly installed sources or destinations; examples shown for explicit selection/import, without provider traffic. |
| Existing v6/v7 | Retain current effective behavior until explicit reviewed migration; preserve all legacy source/template IDs, overrides, destinations, assignments, settings, covers, auth, history and pending/quarantined state. |
| Legacy migration selected | Materialize effective built-in definitions and needed template policy into installation ownership with stable references, versioned atomic state transition and verified backup. No destination recreation or automatic activation. |
| Rollback | Restore matching state snapshot and compatible image as documented for v7; image-only rollback cannot be promised after a future schema upgrade. Never reset production data. |

Absence of `managed-state.json` alone is not sufficient evidence of an unused data
directory; auth/history/provisioning may remain. Test explicit classification and
interrupted migration. Do not invent a startup reset or irreversible automatic
migration. All clean-install tests use synthetic temporary roots/independent volumes.

## Reviewable work sequence

| Issue / focused PR | Scope and dependency |
| --- | --- |
| [#546](https://github.com/eXPerience83/news-bulletin-playlist/issues/546) | This source codec, contract, risk matrix and tests. |
| [#547](https://github.com/eXPerience83/news-bulletin-playlist/issues/547) | Read-only snapshots and authenticated individual/batch Admin downloads. |
| [#548](https://github.com/eXPerience83/news-bulletin-playlist/issues/548) | Lossless installed-source capability/persistence support; prerequisite to apply. |
| [#549](https://github.com/eXPerience83/news-bulletin-playlist/issues/549) | Source preview/conflicts/mapping and atomic apply/UI, after #548. |
| [#550](https://github.com/eXPerience83/news-bulletin-playlist/issues/550) | Effective self-contained playlist ZIP export and portable identity. |
| [#551](https://github.com/eXPerience83/news-bulletin-playlist/issues/551) | Secure ZIP preview/apply as drafts, asset recovery and idempotence. |
| [#552](https://github.com/eXPerience83/news-bulletin-playlist/issues/552) | Optional defaults and explicit lossless legacy migration, after portable round trips. |
| [#553](https://github.com/eXPerience83/news-bulletin-playlist/issues/553) | Isolated empty-install end-to-end acceptance and migration/rollback evidence. |

Existing #259/#516–518 and #527/#528 implementations are reused; their outstanding
operator acceptance is not replaced by new issues. #541 is resolved. #450 editorial
rules, source expansion, Python/Docker promotion and production deployment remain
separate. No merge, Edge publication, TrueNAS change or real Spotify action is
authorized by this design.


### v11 fresh-install source examples (opt-in)

A newly claimed v11 installation contains **no installed sources**, no installed
playlist templates and no Spotify destinations. The 13 bundled sources are
examples only. Visit **Admin → Sources** to download a preset JSON, then use
**Import sources** to preview and explicitly apply the desired source. These
GET/preview operations never write configuration or require Spotify OAuth.
The source's processing capabilities are preserved by portable JSON v1; the
local installed identity is allocated by the existing import conflict and
canonical Spotify-show deduplication rules. Reimporting an identical example
is a no-op. Legacy v6–v10 installations preserve their frozen installed
catalogue, overrides, UUIDs and destinations; they are not reset to empty.

The bundled playlist examples and draft-from-example experience are part of
the next acceptance block and do not authorize automatic Spotify creation.

## Optional playlist examples in fresh v11 installations

Fresh v11 installations have **zero** installed sources, playlists, and Spotify
destinations. The image provides seven **read-only playlist examples** separately
from the installation-owned catalogue. Opening Admin does not install them.

To use an example, first download each missing source's portable JSON from
Admin → Sources and explicitly import/confirm it. Example requirements are
matched against installed sources by their canonical Spotify show identity, not
their image-owned source ID. Missing, ambiguous, or disabled sources block
the conversion rather than silently losing assignments. The authenticated,
CSRF-protected **Create local draft from example** action then creates a
deterministic, idempotent owner-controlled draft. Repeat submissions do not
overwrite subsequent edits. No OAuth, playlist creation, Spotify write, or
scheduler operation occurs during this action.

The example's bundled cover is copied as a verified, content-addressed JPEG to
installation-owned `/data/custom-covers` before the v11 state references it.
Exact duration seconds, source-specific duration exceptions, retention, ordering,
country/language and description are preserved in the native draft; imported ZIP
provenance is **not** forged. The draft remains editable. Only the separate
Spotify activation action (requiring Spotify authorization) can publish it.
The previous v6–v10 installation-owned catalogue and destinations are unaffected.
