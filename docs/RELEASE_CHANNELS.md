# Container release channels

The GHCR package is:

`ghcr.io/experience83/news-bulletin-playlist`

See [container sources and notices](#container-sources-and-notices) for the exact image digest before pulling, deploying or sharing a copy.

For **0.3.0b1** (forward-only schema v11), read [the v11 beta acceptance checklist](BETA_V11_ACCEPTANCE.md). The [0.2.3b1 null-catalogue recovery document](BETA_TRUENAS_RECOVERY.md) is historical and must not be used as a v11 upgrade/rollback procedure. A Python prerelease version in source or a merged PR does **not** publish a container; publication requires separate owner authorization. Never advance stable/latest for this beta while operator acceptance (#527/#528/#562/#565) is pending.

Publication channels deliberately represent different trust levels:

`edge -> stable = latest`

| Tag | Source | Moves when | Intended use |
| --- | --- | --- | --- |
| `edge` / `edge-amd64` | Current integrated `main` | Only after **Publish edge AMD64** is manually dispatched from current `main` and succeeds | Normal experimental deployment |
| `stable` / `stable-amd64` | Newest exact stable release | Owner dispatch from main with `vMAJOR.MINOR.PATCH` and the approved source SHA | Stable deployment |
| `latest` | Same image as `stable` | Only together with `stable` | Conventional alias for latest stable |
| `sha-<full-sha>` | Integrated `main` revision published by edge | Revision-specific and never intentionally overwritten | Integrated-build audit/debug/rollback |
| `vMAJOR.MINOR.PATCH` | One stable release image | Version-specific and never intentionally overwritten | Named stable release/rollback |
| `@sha256:<digest>` | Exact registry manifest | Never moves | Exact reproduction/rollback |

`latest` must never follow `dev` or `edge`.

The project currently publishes AMD64 images. Both the generic channel and its `*-amd64` alias point at the same AMD64 image. TrueNAS uses the architecture-explicit alias so a future multi-architecture transition cannot silently change the platform used by an existing deployment.

## Pre-merge validation

Use the Container CI job or a local build for a PR. The historical `dev`, `dev-amd64`
and `candidate-pr-<PR>-<short-sha>` references may still exist. Keep their recorded
digests for provenance. PR comments and CI cannot publish new candidate images.

## Beta: isolated immutable 0.3.0b1 candidate

The optional **Publish beta 0.3.0b1 AMD64 (immutable only)** workflow is a
**manual**, repository-owner-only `workflow_dispatch` operation on the exact
current `main` SHA. The operator must provide that full 40-character SHA, which must match both
the checked-out revision and the remote current main before building **and**
before publishing. The workflow verifies package metadata, builds and
smoke-tests the same image and publishes only:

`ghcr.io/experience83/news-bulletin-playlist:beta-0.3.0b1-<full-main-sha>`

It verifies the corresponding immutable GHCR manifest digest and prints
`ghcr.io/experience83/news-bulletin-playlist@sha256:<digest>` in the Actions
summary. A conflicting pre-existing tag fails closed. The workflow **treats**
the beta tag as immutable and serializes its own executions, but GHCR tag
immutability against *other* writers is not established here: a separate
authorized publisher may still be able to overwrite the tag. Always save and
deploy by the verified `@sha256:<digest>`, not by trusting a tag to remain
unchanged indefinitely. **It never moves**
`edge`, `edge-amd64`, `stable`, `stable-amd64`, `latest`, `dev`
or `dev-amd64`, and does not deploy to TrueNAS.

This is an **available workflow only**, not authorization to run it or to
change production. Its beta image inherits forward-only v11 behavior; the
owner's specific no-backup cutover decision and the separate production
GO/NO-GO contract are recorded in [beta acceptance](BETA_V11_ACCEPTANCE.md)
and [issue #565](https://github.com/eXPerience83/news-bulletin-playlist/issues/565).

## Edge: integrated main

`edge` is published deliberately from the current `main` tip by manually running **Publish edge AMD64** in GitHub Actions. A successful run publishes:

- `edge`;
- `edge-amd64`;
- `sha-<full-main-sha>`.

The serialized publication job builds and smoke-tests the exact current `main` candidate before touching the mutable edge aliases. It verifies that the source SHA is still the current `main` tip before building, again before registry publication and immediately before mutable promotion. The workflow publishes or reuses the immutable `sha-<full-main-sha>` reference, verifies that its resolved image matches the tested local image, and promotes that exact digest to `edge` / `edge-amd64`. An older queued manual run therefore cannot move `edge` backwards after `main` has advanced.

`sha-<full-main-sha>` is the immutable integrated-build reference. The workflow creates it only when absent, reuses it only when its image content matches the tested build, and fails rather than replacing a conflicting existing tag. `edge` and `edge-amd64` are then promoted together from that exact digest and verified against it.

The checked-in TrueNAS deployment follows:

`ghcr.io/experience83/news-bulletin-playlist:edge-amd64`

This means the normal NAS instance consumes only code that has already been integrated into `main`. It remains on the previous edge image until **Publish edge AMD64** is deliberately run again.

## Stable and latest

Creating a Git tag alone does not publish an image. For a fresh **Publish stable AMD64**
dispatch from `main`, the owner supplies the exact Docker version `vMAJOR.MINOR.PATCH` and
the separately approved 40-character commit SHA in `source_sha`. The Git tag is
`release-MAJOR.MINOR.PATCH`. Docker and the OCI version label retain the leading `v`.

[Legacy version tags](https://github.com/eXPerience83/news-bulletin-playlist/rules/30625529)
blocks creation, updates and deletion of Git `v*` tags. [Release tags](https://github.com/eXPerience83/news-bulletin-playlist/rules/30625531)
allows ordinary creation of `release-*` tags and blocks updates and deletion. Both
rulesets are active without bypass. The existing Git `v0.1.3` is eligible only for
recovery with both original evidence fields and all the checks below.

Stable compares the numeric major, minor and patch across both Git namespaces.
Only exact SemVer triples without leading zeroes count. A duplicate version in both
namespaces blocks publication even at the same commit. The requested version must be
the maximum across all refs, including tags outside main. Its commit must be in main
history and match the approved SHA, the package version and runtime `__version__`.

The workflow loads its check from the dispatch revision. It reads current remote refs
before checkout of the approved source, immediately before the first version push
and before alias promotion. It verifies unchanged main, the original tag object,
the peeled commit, ancestry and the numeric maximum each time. Use a fresh dispatch
after a failure.

The exact `vMAJOR.MINOR.PATCH` container tag is treated as immutable. If it already exists with the same tested image, a fresh dispatch may reuse it; if it points at different image content, publication fails instead of overwriting the release.

After validation, the exact release digest is promoted to:

- `stable`;
- `stable-amd64`;
- `latest`.

Stable scans the exact tested image before registry login, using the policy from the executing workflow revision in main history rather than assuming an old source tag contains the checker. A manual retry must use the current trusted workflow; historical workflow definitions are not retroactively changed. Fixable critical findings or incomplete evidence prevent publication.

The stable workflow does not rewrite the integrated `sha-<full-main-sha>` tag; that tag belongs to the edge build for that `main` revision. The versioned stable tag and immutable registry digest are the authoritative exact references for the stable build.

The three mutable stable aliases are promoted together from one exact digest and verified afterward. Checking the newest Git tag and updating GHCR are separate operations. Pause other tag and registry writers during promotion. If a newer exact Git tag appears, it blocks older versions even during recovery.

After a partial promotion, inspect all aliases and the version tag. Use the original run's version push or promotion log for the digest and its `stable-image-security` artifact for `publication-image-id.txt`. Verify `publication-source-revision.txt` against the release commit. Stop if evidence is missing or the version tag differs from the recorded digest. Dispatch the same eligible version and approved SHA with the original digest in `recover_digest` and the tested image ID in `recover_image_id`. Leave both fields empty for a new build.

Recovery checks the existing tag, pulls the exact digest and verifies its image ID, AMD64 platform and source/version labels. It repeats smoke, security and source checks and verifies the version tag again before promoting the aliases. It never writes the version tag. Keep the existing immutable references and reconcile the aliases in the next authorized promotion.

Keep the reviewed coverage profile, LICENSE and THIRD_PARTY_NOTICES.txt in
main until the promotion is complete. If any of these has changed or an
official descriptor has disappeared, leave
the aliases in place. Compare the original evidence with the recovered image.
Use a reviewed change on main to restore the applicable profile or replace
the locator after verifying the same source identity, size and digest.
Repeat the normal recovery with the original inputs and current checks.

Until the first stable release under this contract is published, do not treat any historical `latest` tag as a supported stable channel.

## Stable release operator checklist

Preparing a version in `pyproject.toml`, package `__version__` and `CHANGELOG.md` does **not**
publish a stable image by itself. A stable release is completed only when the exact SemVer Git tag
is created and the stable publication workflow succeeds.

For each stable release:

1. merge the release-preparation PR into `main`;
2. verify `main` contains the intended version and changelog entry;
3. record the approved commit SHA and verify the version is higher than every existing
   stable Git tag. Create `release-MAJOR.MINOR.PATCH` on that commit and read back its SHA;
4. manually dispatch **Publish stable AMD64** from `main` with `vMAJOR.MINOR.PATCH`
   and the approved commit SHA. Verify success;
5. verify GHCR exposes the immutable `:vMAJOR.MINOR.PATCH` image and that `:stable`,
   `:stable-amd64` and `:latest` resolve to the same release digest;
6. optionally attach GitHub Release notes to the existing `release-MAJOR.MINOR.PATCH` tag.

Do not consider a version stable merely because its version metadata was merged. If step 4 is
forgotten, the version exists in source history but no named stable GHCR release is published.

### Accidental release tag

A mistyped high version can block every lower version. A tag on the wrong commit
fails the approved SHA check. Stop all tag and registry writers and preserve the
exact ref, object ID, peeled commit, ruleset JSON, run history and GHCR digests.
Check the highest published version and all aliases. If the tag has been used,
publication is uncertain or the proposed correction could allow a regression, stop
for separate incident review. Keep published tags and images intact.

For a proven unused tag, the owner must explicitly authorize the exact ref, object ID,
correction and temporary ruleset change. Recheck the object ID and freeze writers.
In **Release tags** only, temporarily exclude the single literal full ref, keeping
the ruleset active and bypass empty. Remove only that unused ref with an expected
object ID lease. Restore the original ruleset immediately, even if removal failed.
Read back both rulesets, all affected refs and the maximum version. Record the
before and after evidence before resuming operations. Never change `v*` protection
or add a bypass actor. A replacement tag and a publication each need independent
approval.

## Container sources and notices

Use the digest printed by `docker pull` or the immutable reference in the release record.
For a local copy, inspect its repository digests, platform, source revision and documentation:

```sh
docker image inspect --format '{{json .RepoDigests}} {{.Os}}/{{.Architecture}} {{json .Config.Labels}}' ghcr.io/experience83/news-bulletin-playlist:edge-amd64
```

Use the reference you actually pulled. A tag may have moved. For a registry index,
use `docker buildx imagetools inspect --raw IMAGE@sha256:DIGEST` with that exact
reference and select the single `linux/amd64` descriptor. For an individual
manifest, use its digest directly. The local image ID identifies the configuration.
If the digest, platform or revision is missing or disagrees with the record below,
stop and check the [distribution record](https://github.com/eXPerience83/news-bulletin-playlist/issues/738).
Do not substitute another build or treat the tag as proof of identity.

The [published Edge record](#debian-source-evidence-for-amd64) below covers
the indicated index and AMD64 manifest only. Its [sqv materials](#accessing-the-sqv-sources)
are available anonymously. New builds include
`/usr/share/licenses/news-bulletin-playlist/THIRD_PARTY_NOTICES.txt` and
`org.opencontainers.image.documentation`. The [notices](../THIRD_PARTY_NOTICES.txt)
supplement the installed [licenses](#packaging-and-notices). For an earlier
image use its installed notices and the matching record. A new copy in the
repository does not change the contents of an earlier image.

Container and all three publishers use [the same checker](../scripts/check_container_sources.py)
and [reviewed decisions](../scripts/container-sources.json). It reads the stopped
Linux AMD64 candidate by image ID, including dpkg status, binary and source
versions, architecture, Built-Using, Static-Built-Using, Debian notices, sqv,
CPython, Pillow and the installed licenses. It checks the ordered base layers
and the two FROM references. The layer prefix binds inherited content, including
the base's pip and its notices. The four product copies and data-directory
layer may vary with the application. Review changes to their scope separately.

Container keeps its existing inventory and adds the actual layer IDs and
the inherited runtime hashes. Held packages count as installed. It
reports differences offline so an unrelated development PR can continue.
Missing required local notices, invalid identity or changed sqv bytes or identity fail
immediately. A publisher checks the exact scanned image ID before registry
login and stops on any unreviewed difference. Stable uses the policy, checker
and notices from the trusted workflow revision, including during recovery.
The candidate Dockerfile comes from the approved source revision.

### Reviewing a change

Use the existing Container artifact or run
`bash scripts/check-container-sources.sh IMAGE inventory OUTPUT` from the
checkout on a local image. Compare the changed rows and layers only. Keep
the previous evidence by digest. Each package entry records binary version,
architecture, source, full source version and copyright SHA-256. A changed
version requires review even with an identical notice. Check the matching
source set and relevant files, then update the decision and the affected
fingerprints together. Repeat the check on the same image. Never infer
delivery from the existence of a similar version.

For this candidate, seven exact pairs have notice decisions (debconf, libbsd,
libmd, ncurses, pcre2, tzdata and zlib). The 37 official references pin Debian
descriptors by URL, size and digest. They record technical identification
for mixed or unresolved cases. Check the complete source set and the applicable
delivery terms before relying on any reference. The 65 sqv inputs are tied to
the pinned source guide. The shared archive covers five installed pairs and
five more linked identities. The gate compares public manifests, direct
locators, release asset names, sizes and digests, and the original CPython
asset. Use the archive's separate retrieval checks for public bytes.

**Publication hold.** The current policy requires additional materials for
13 installed pairs. See the [proposed batches](https://github.com/eXPerience83/news-bulletin-playlist/issues/738#issuecomment-8123696393)
and [historical digest record](https://github.com/eXPerience83/news-bulletin-playlist/issues/738#issuecomment-8123692748).
After separate authorization and verified delivery, add only the accepted
manifest pins to the policy. For a different route, document the decision
and its exact scope before changing the classification. Preserve outstanding
questions on source delivery, notices and relinking. A passing technical
check alone gives no authority to publish. The historical Stable image
predates the current guide and product license. Preserve its own evidence
and resolve its distribution scope separately.

For each new delivery keep this guide alongside the download instructions.
Record the immutable registry digest, selected manifest, architecture, version,
source revision and matching materials in the public distribution record.
Reuse the same links only after comparing the actual packages, embedded code,
notices and inherited layers. Keep earlier records. A locally built image has no
published digest until distribution. Verify the package page and an anonymous
download before treating the route as available to recipients.

For a single image, check the description and documentation labels in its
configuration. For an OCI index, check the index annotations separately.
GHCR uses the index description for multi-platform images. A local Docker
build can retain image labels without retaining index annotations. The
[package page](https://github.com/users/eXPerience83/packages/container/package/news-bulletin-playlist)
should link this guide through its repository README. Confirm the rendered
link for the actual version. A missing link is a delivery gap. Do not rewrite
an immutable tag or change an alias digest to add an annotation.

To preview the proposed index metadata without publishing, use the exact
registry reference in `ref`. This preview creates no tag and does not attest
to what GHCR displays:

```sh
docker buildx imagetools create --dry-run \
  --annotation 'index:org.opencontainers.image.description=News Bulletin Playlist. Sources and notices: https://github.com/eXPerience83/news-bulletin-playlist/blob/main/docs/RELEASE_CHANNELS.md#container-sources-and-notices' \
  --annotation 'index:org.opencontainers.image.documentation=https://github.com/eXPerience83/news-bulletin-playlist/blob/main/docs/RELEASE_CHANNELS.md#container-sources-and-notices' \
  "$ref"
```

## Debian source evidence for AMD64

Use the [distribution record](https://github.com/eXPerience83/news-bulletin-playlist/issues/738) to match the recipient's image to the exact source identities. The [durable receipt](https://github.com/eXPerience83/news-bulletin-playlist/issues/738#issuecomment-8077449284) retains the source pairs, version delta and projection hashes. The linked CI reports are temporary. A local build, a registry digest and a deployed instance each need their own evidence.

- **Published Edge, checked 2026-12-25.** The public index `sha256:98fd8949d3a2f50ff54d4746628a548b08527721ae785a9eefb0bcba3750643a` selects Linux AMD64 manifest `sha256:afb803b895d4694a94b2cd8c551b8add6fcbc9464c73b2340d6176c815181539`. Its configuration identifies `f62f0f662d6deb6fd1908e231ee8ed2c70c3ac5a`. The [published-image scan](https://github.com/eXPerience83/news-bulletin-playlist/actions/runs/51063675017/artifacts/17547649167) matches the ordered layer identities.
- **Local candidate.** The [inventory](https://github.com/eXPerience83/news-bulletin-playlist/actions/runs/51526941566/artifacts/17744092206) and [scan](https://github.com/eXPerience83/news-bulletin-playlist/actions/runs/51526941566/artifacts/17743447898) identify `sha256:b0350d8108a0e82514f2913e3e749cf28acbd597b304d4bb5d7c80ec0dbd58fc` from `a7b9dee571bee2d90e40363c7cf93af902b90061`. Its tree matches the integrated #773 tree. The subsequent #774 changed only cover-rendering CI, its documentation and tests. The candidate uses a different Python base and all four inherited layers differ.

Both reports show 88 Debian packages mapping to 62 source pairs. The version delta is `shadow` for `login.defs` and `passwd`. Edge uses `1:4.17.4-2` and the candidate uses `1:4.17.5-0+deb13u1`. Both installed notice paths in the candidate match the [earlier Debian copyright text](https://sources.debian.org/data/main/s/shadow/1%3A4.17.4-2/debian/copyright) with SHA-256 `305494b6f5f6bb65ead9160077d4fdf45ccdf06de7c958ff96f27a632b8729a3`. Preserve the notices and assess the GPL-covered files actually included. Keep the two source versions separate.

The common source identities include glibc `2.41-12+deb13u6`, libzstd `1.5.7+dfsg-1+deb13u1`, OpenSSL `3.5.10-1~deb13u1` and rust-sequoia-sqv `1.3.0-3`. Reuse exact evidence for the applicable files. Retain the original notices, check the corresponding source and replacement requirements for linked libraries, and distinguish OpenSSL and zstd library terms from other files in their source packages.

### Accessing the sqv sources

For the published AMD64 Edge manifest above, `sqv 1.3.0-3+b2` comes from
`rust-sequoia-sqv 1.3.0-3` (LGPL-2.0-or-later). Inside that image, see
`/usr/share/doc/sqv/copyright` and `/usr/share/common-licenses/LGPL-2`.
The [distribution record](https://github.com/eXPerience83/news-bulletin-playlist/issues/738#issuecomment-8087468233) also links these materials for
recipients of the earlier image.

The [principal source](https://github.com/eXPerience83/third-party-sources/releases/tag/debian-trixie-files-3b883eea9080)
and [five Rust libraries](https://github.com/eXPerience83/third-party-sources/releases/tag/debian-trixie-files-402445c469ed) are separate public releases.
The [principal manifest](https://github.com/eXPerience83/third-party-sources/blob/0e44b423356052230d5da696866c86006c668386/manifests/debian-trixie-files-3b883eea9080.tsv)
and [library manifest](https://github.com/eXPerience83/third-party-sources/blob/ba829136d65d9dec5590599513fa89019da3b3c6/manifests/debian-trixie-files-402445c469ed.tsv) map the digest-named assets to
native names, sizes and SHA-256 hashes. The principal manifest SHA-256 is
`2759db7fc602308ce6e6d5b3142888fcde4bf1dc9c851dff07a0a05874cde558`.
The library manifest SHA-256 is
`e0c4191b0de3bb3afb4fc469bd6401ac12c9f47dcd286de0d8d41aa1a0d49d94`.

Use a trusted checkout of [third-party-sources at ba829136](https://github.com/eXPerience83/third-party-sources/tree/ba829136d65d9dec5590599513fa89019da3b3c6).
From its root, with Python 3 and `dpkg-source`, run the following in a fresh
working copy. The [anonymous reader](https://github.com/eXPerience83/third-party-sources/blob/ba829136d65d9dec5590599513fa89019da3b3c6/docs/debian-sqv-source-access.md#recover-a-cataloged-identity)
verifies each release manifest against the catalog and checks each file and
descriptor before restoring native names. Extract only after successful retrieval.

```sh
set -eu
test "$(git rev-parse HEAD)" = "ba829136d65d9dec5590599513fa89019da3b3c6"
while read -r package version; do
  python3 scripts/archive_ubuntu.py retrieve-debian --distribution debian \
    --package "$package" --version "$version" --output "$package"
  dpkg-source -x "$package"/*.dsc "$package-unpacked"
done <<'PAIRS'
rust-sequoia-sqv 1.3.0-3
rust-buffered-reader 1.3.1-2
rust-nettle 7.3.0-1
rust-nettle-sys 2.3.1-1
rust-sequoia-openpgp 2.0.0-2+deb13u1
rust-sequoia-policy-config 0.8.0-1
PAIRS
```

The principal set contains the Debian packaging and build recipe.
For AMD64, `debian/rules` selects Cargo, fat LTO, one codegen unit and size
optimization. `debian/control` specifies the Debian Rust dependencies and
Nettle backend. The upstream Cargo.lock alone cannot identify the Debian
build inputs. The [earlier verification](https://github.com/eXPerience83/news-bulletin-playlist/issues/738#issuecomment-7733333413)
identified 65 linked source identities, including the six Built-Using entries
in the candidate's Static-Built-Using list. The [remaining inputs](https://github.com/eXPerience83/third-party-sources/blob/ba829136d65d9dec5590599513fa89019da3b3c6/docs/debian-sqv-source-access.md#sqv-and-built-using-7)
include rustc and 59 additional entries. Use the exact Debian versions,
authenticated source indices and descriptor checks described there.
Use the [Debian buildinfo](https://buildinfos.debian.net/buildinfo-pool/r/rust-sequoia-sqv/rust-sequoia-sqv_1.3.0-3+b2_amd64.buildinfo)
for AMD64, SHA-256 `5c7649b779653662f668f5797bd2d721fab21cb8379b990c4b0302fb71aaa473`.
The [build record and candidate recipe](https://github.com/eXPerience83/news-bulletin-playlist/issues/738#issuecomment-8088120032)
identify the toolchain and historical indices. The six archived packages are
only part of the inputs. A successful extraction does not establish a working
relink, complete source coverage or legal sufficiency of this channel.

For the same Edge digest, see the [shared Debian evidence](https://github.com/eXPerience83/news-bulletin-playlist/issues/738#issuecomment-8092886737)
for Berkeley DB, GDBM, libseccomp and Readline. These sources are separate from
the sqv releases. The [shared release](https://github.com/eXPerience83/third-party-sources/releases/tag/debian-trixie-files-1f72d0638d17)
contains all four sets. Its [manifest](https://github.com/eXPerience83/third-party-sources/blob/1ac879bb1137ff6f1dfd4fc588725baaa263f37e/manifests/debian-trixie-files-1f72d0638d17.tsv)
has SHA-256 `92b8eff1385dc12435db665aaf99965e7b9209da41da299d6e98770bb47cdd01`.
Use the [catalogued Debian recovery procedure](https://github.com/eXPerience83/third-party-sources/blob/1ac879bb1137ff6f1dfd4fc588725baaa263f37e/docs/debian-sqv-source-access.md#recover-a-cataloged-identity)
from a trusted checkout at that same revision
with the exact source pairs `db5.3 5.3.28+dfsg2-9`, `gdbm 1.24-2`,
`libseccomp 2.6.0-2` and `readline 8.2-6`. Check the relevant installed
`/usr/share/doc/*/copyright` files and the scope of any linked works separately.

For the CPython extensions, use the [original Python-3.15.3.tar.xz](https://github.com/eXPerience83/third-party-sources/releases/download/python-build-standalone-20261208/Python-3.15.3.tar.xz)
with SHA-256 `56662f9aa410e0477977b21dcda5f81884e5e0083c915e7259d2f4ccde4fb1a8`.
The [archive record](https://github.com/eXPerience83/third-party-sources/blob/1ac879bb1137ff6f1dfd4fc588725baaa263f37e/manifests/python-build-standalone-20261208.json)
identifies the same original. For the Debian-based images use the
[Docker Library recipe](https://github.com/docker-library/python/blob/f1fcb08066ab2a5cddd2de42570e6e7d737d0488/3.15/slim-trixie/Dockerfile)
and the [base records for Edge and the candidate](https://github.com/eXPerience83/news-bulletin-playlist/issues/738#issuecomment-8092886737).
The standalone Python patches and Berkeley DB 6 archive are for a different build.
The source includes `Modules/_dbmmodule.c`, `Modules/_gdbmmodule.c` and
`Modules/readline.c`. Preserve the installed `pyconfig.h`, sysconfig data
and Makefile for that base alongside the recipe.

Before relying on this evidence for another digest, compare the actual source pairs, linked inputs, notices and inherited layers. Keep the earlier evidence for prior recipients, including the review of wheel layers and embedded native libraries. See [cover provenance](PLAYLIST_COVERS.md#public-release-and-asset-rights) for the approved replacement and the limits of that approval for earlier copies.

### Packaging and notices

The builder verifies the Linux AMD64 uv archive against the version and checksum in `pyproject.toml`, then installs the project and its runtime dependencies into `/opt/venv` with the project's three-day cutoff and isolated build. The runtime uses the same pinned Python base, copies the installed environment and performs its setup offline. The interpreter and console script use the same path in both stages. The base's pip and bundled notices remain part of the image.

Inspect the installed notices under `/opt/venv/lib/python3.15/site-packages/*.dist-info/licenses/`, the Pillow component records under its `sboms/` directory and the product license at `/usr/share/licenses/news-bulletin-playlist/LICENSE`. Preserve the source and notice evidence for earlier images containing a wheel layer. For new candidates compare the actual runtime files and inherited layers with the reviewed evidence before relying on it.

The Docker distribution uses Pillow with FreeType. Portions of this software are based on the work of the [FreeType Team](https://www.freetype.org/). The original FreeType license and the notices for the bundled codecs are in Pillow's installed `licenses/LICENSE`.

## Image reproduction and compatibility

> **Forward-only v11 exception:** the immutable references below reproduce an **image**, not a compatible configuration schema. Once `managed-state-v11.json` is the operative authority, there is **no supported downgrade to a pre-v11 image**, even when its digest is known. Never represent an image-only rollback or an old `managed-state.json` as v11 recovery. Preserve full independent `/data` backups and stop for operator investigation on failed cutover. Refer to [the v11 acceptance checklist](BETA_V11_ACCEPTANCE.md).

Mutable channels are convenient deployment pointers, not exact evidence. For deterministic rollback use one of the immutable references recorded by publication:

- a historical candidate-specific tag with its recorded digest for audit;
- `sha-<full-main-sha>` for an integrated edge build;
- `vMAJOR.MINOR.PATCH` for a named stable release;
- or, most exactly, `ghcr.io/experience83/news-bulletin-playlist@sha256:<digest>`.

The `/data` dataset remains external to the image, so changing image channels does not itself erase SQLite state, Spotify authorization, or managed configuration.
