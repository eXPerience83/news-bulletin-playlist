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

Stable scans the exact tested image before registry login, using the policy from the executing workflow revision in main history. A manual retry must use the current trusted workflow. Incomplete evidence always prevents publication. Critical findings, including those without a fix, block publication by default. Only the owner's [explicit, expiring decision for the exact report and attempt](SECURITY_CHECKS.md) can authorize an exception.

The stable workflow does not rewrite the integrated `sha-<full-main-sha>` tag; that tag belongs to the edge build for that `main` revision. The versioned stable tag and immutable registry digest are the authoritative exact references for the stable build.

The three mutable stable aliases are promoted together from one exact digest and verified afterward. Checking the newest Git tag and updating GHCR are separate operations. Pause other tag and registry writers during promotion. If a newer exact Git tag appears, it blocks older versions even during recovery.

After a partial promotion, inspect all aliases and the version tag. Preserve the original version-step log and unmodified `stable-image-security` ZIP in private storage before the seven-day expiry. Verify the owner, repository, workflow, original run, first attempt, artifact ID and source revision in Actions. Check `publication-source-revision.txt` against the release commit. Confirm that the original dispatch had an empty `recover_digest`. A later recovery receipt cannot replace it.

For a run with a `stable-evidence` line, verify both files **before dispatching recovery**. Use the project's Python 3.15 environment and independently recorded values. Run `python3.15 scripts/verify_stable_evidence.py original.zip version.log --run-id RUN --attempt 1 --artifact-id ID --revision SHA --version VERSION`. Check the digest against the original version push or, for a reused tag, the original version-step receipt or promotion log. Confirm that the version tag still resolves to that digest. If either original file is lost, the receipt is incomplete or a check fails, stop and reconcile manually. A current tag cannot supply missing evidence.

If the first version push completed and the run stopped before emitting its receipt, verify the original push log manually. Require the exact version reference and digest in that log. Match the original artifact ID and ZIP SHA-256 to Actions, check its source revision and tested image ID, and compare the registry image at the logged digest to that ID. A malformed receipt or a lost log blocks this path. For earlier workflows without receipts, require the original version push or promotion log covering the digest and the original artifact with the tested image ID. Stop if the evidence is unavailable or the version tag differs.

Only after these checks may the owner dispatch the same eligible version and approved SHA. Use the verifier’s exact `recover_digest` and `recover_image_id` outputs for a verified receipt. For the manual checks, use the independently verified originals. Leave both fields empty for a new build.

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
For a same-tag Python digest refresh, Renovate proposes both FROM pins and
the inventory reference together. Container checks the actual candidate
against the PR base policy with only that reference replaced. Different
layers, packages, sources or notices require separate review. Check registry
provenance and maturity before merging. This comparison does not authorize
publication.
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

### Reviewed Debian coverage for the AMD64 candidate

The [candidate inventory](https://github.com/eXPerience83/news-bulletin-playlist/issues/738#issuecomment-8130264243)
maps 88 installed packages to 62 source pairs. The local image ID
`sha256:cac25019e223555fa6876ac0604ab6e80d12e45840af12afe251af960e6af85b`
identifies the image from revision `2651b343ce39d47416c1584a5dce1fa8274c4d83`.
Its [inventory](https://github.com/eXPerience83/news-bulletin-playlist/actions/runs/52155702966/artifacts/17994398190)
and [Trivy scan](https://github.com/eXPerience83/news-bulletin-playlist/actions/runs/52155702966/artifacts/17994187897)
support this coverage. The tree matches main at `8ec3c768b2524d245eeeff97091c7f5315699713`.
Use the registry digests below for the earlier deliveries. The policy requires
archived materials for 42 installed pairs and five additional linked identities.
The policy retains the [notice and reference decisions](https://github.com/eXPerience83/news-bulletin-playlist/issues/738#issuecomment-8130276166)
for the reviewed files only.

- **Notices.** Keep the installed copyright and license texts for debconf,
  libbsd, libmd, ncurses, pcre2, tzdata and zlib. The policy pins each binary,
  source version, architecture and notice hash.
- **Official references.** The 13 links below identify the exact Debian
  descriptors. Keep the notices for the installed files. For libcap2 and
  libzstd1 use the BSD option. For cdebconf, lz4 and xxhash the decision
  covers only the installed libraries. For OpenSSL retain the Apache license
  and applicable NOTICE for the executable, library and legacy provider.
  The Debian keyring decision covers keys, links and documentation. The
  xz-utils decision covers only liblzma5 and its SONAME link under 0BSD.
- **Archive.** The nine candidate lots below supplement the three existing
  manifests in the [sqv and shared Debian records](#accessing-the-sqv-sources).
  The archive includes the generated dash material, init-system-helpers
  scripts, netbase data, PAM, Perl and the sources for libgcc-s1 and
  libstdc++6. Keep the installed notices and common license texts alongside
  the [container notices](../THIRD_PARTY_NOTICES.txt).

| Official source | Descriptor SHA-256 | Bytes |
|---|---|---:|
| [bzip2 1.0.8-6](https://deb.debian.org/debian/pool/main/b/bzip2/bzip2_1.0.8-6.dsc) | `cd3bfd77254a6b5ef1be144bdc90a0dd374bc8206afd98ba4abf828741b79820` | 1604 |
| [cdebconf 0.280](https://deb.debian.org/debian/pool/main/c/cdebconf/cdebconf_0.280.dsc) | `36cdaa45fca445d2164fbdd81faad9918d748fa703678d8af237354d5744b1d1` | 2703 |
| [debian-archive-keyring 2025.1](https://deb.debian.org/debian/pool/main/d/debian-archive-keyring/debian-archive-keyring_2025.1.dsc) | `09604bd8d4562a1e942e5d1a19a6b82447cbdeb2e7c7f0df7c32a2503647ea47` | 1267 |
| [libcap2 1:2.75-10+deb13u1](https://deb.debian.org/debian/pool/main/libc/libcap2/libcap2_2.75-10+deb13u1.dsc) | `cb6af220de216655ec55bb1f5abf3fa8f03e82c9956f120b313056e895c02ea6` | 2714 |
| [libffi 3.4.8-2](https://deb.debian.org/debian/pool/main/libf/libffi/libffi_3.4.8-2.dsc) | `4424defe3f37c0084f062e03330b2ba3d3f927367c33be455cfacf7f85a78161` | 1948 |
| [libselinux 3.8.1-1](https://deb.debian.org/debian/pool/main/libs/libselinux/libselinux_3.8.1-1.dsc) | `e430b782a396e266f86c32fa779efadebfd40e6a0d10ddbd786fc47905f723b9` | 3013 |
| [libzstd 1.5.7+dfsg-1+deb13u1](https://deb.debian.org/debian-security/pool/updates/main/libz/libzstd/libzstd_1.5.7+dfsg-1+deb13u1.dsc) | `32f2d49685864a4f03f639ac59cfd19674b650e1f2b007705b01342cb0fd5cc3` | 2403 |
| [lz4 1.10.0-4](https://deb.debian.org/debian/pool/main/l/lz4/lz4_1.10.0-4.dsc) | `394c635aa75a21cd5896680e48821c05336645072ae866b2717d53f36b9ba851` | 1941 |
| [mpdecimal 4.0.1-5](https://deb.debian.org/debian/pool/main/m/mpdecimal/mpdecimal_4.0.1-5.dsc) | `c9a381b980ac0a886d573e860736fb7f9bd8a89fb7cc590f6a5edf3db73ce7c9` | 2109 |
| [openssl 3.5.10-1~deb13u1](https://deb.debian.org/debian-security/pool/updates/main/o/openssl/openssl_3.5.10-1~deb13u1.dsc) | `6f27da43277909bd1552ee6b8e3b004d42d49f3482366fb5a87338f354771b8f` | 2717 |
| [sqlite3 3.46.1-7+deb13u2](https://deb.debian.org/debian/pool/main/s/sqlite3/sqlite3_3.46.1-7+deb13u2.dsc) | `46e1eec171e11108fc436e45309b635b601029726b6ffd3bf435bb474e511638` | 2673 |
| [xxhash 0.8.3-2](https://deb.debian.org/debian/pool/main/x/xxhash/xxhash_0.8.3-2.dsc) | `9d1f7aaace7871fbdb8775d756c6eaca84e6ad5d8e9c6ac465b7e0adc06ff90c` | 1969 |
| [xz-utils 5.8.1-1+deb13u2](https://deb.debian.org/debian-security/pool/updates/main/x/xz-utils/xz-utils_5.8.1-1+deb13u2.dsc) | `f02574465dcb7da3d5b7bdfc20ea350248c3371b0df36bb005152af80d61cdfc` | 2562 |

The gate checks the 13 descriptors, pinned public manifests, direct locators,
asset names, sizes and digests, the sqv guide and the original CPython asset.
For a change in files, licenses, links, modifications or delivery terms,
review the affected decision before reuse. Stop on missing materials,
unclassified pairs, changed identities or unreviewed layers.

### Published Debian source sets

Use the [catalogued recovery procedure](https://github.com/eXPerience83/third-party-sources/blob/0890b2bc5379a1810cdb933425a0596337127f9c/docs/debian-sqv-source-access.md#recover-a-cataloged-identity)
from a trusted checkout at `0890b2bc5379a1810cdb933425a0596337127f9c`.
Select the exact source and version from the inventory. The TSV maps each
native filename to its size, digest and release. The reader verifies the
files and descriptor before extraction. See the [public recovery receipts](https://github.com/eXPerience83/third-party-sources/issues/6#issuecomment-8132356843).

| Lot | Release | TSV SHA-256 and pinned manifest |
|---|---|---|
| 1 | [debian-trixie-files-e543426a7b09](https://github.com/eXPerience83/third-party-sources/releases/tag/debian-trixie-files-e543426a7b09) | [`78d9733d3e5228aba99922f298e1662fce36a318afb2b108f35f7a6d38d2b98b`](https://github.com/eXPerience83/third-party-sources/blob/3f130a22b2163fc30ce55f04c1e08b89e31e2218/manifests/debian-trixie-files-e543426a7b09.tsv) |
| 3 | [debian-trixie-files-7dd80015dd01](https://github.com/eXPerience83/third-party-sources/releases/tag/debian-trixie-files-7dd80015dd01) | [`5af4477c31b79eda5a2d801f9321a457737bd3cd75f1cd75075835c4f5a3d663`](https://github.com/eXPerience83/third-party-sources/blob/7d141e62778ebd8b70f7a8109a16d08414a475dc/manifests/debian-trixie-files-7dd80015dd01.tsv) |
| 4 | [debian-trixie-files-ab9977d8013a](https://github.com/eXPerience83/third-party-sources/releases/tag/debian-trixie-files-ab9977d8013a) | [`2055651491fd9ab1ee5ab86828f8fb6f27525a2a58328143ef29998822377b21`](https://github.com/eXPerience83/third-party-sources/blob/6d8b9c9584e4519bad9fcd4b747ef2cb0c98c47b/manifests/debian-trixie-files-ab9977d8013a.tsv) |
| 6 | [debian-trixie-files-de0b59e2e020](https://github.com/eXPerience83/third-party-sources/releases/tag/debian-trixie-files-de0b59e2e020) | [`d63205cb5c7f68f761c95d39c9658ac3408d3e53473ba884f893517e1599b664`](https://github.com/eXPerience83/third-party-sources/blob/6e642b028d88088430a88f695f94628d1fb403a9/manifests/debian-trixie-files-de0b59e2e020.tsv) |
| 7 | [debian-trixie-files-7133b770ff98](https://github.com/eXPerience83/third-party-sources/releases/tag/debian-trixie-files-7133b770ff98) | [`b0d2ed9d660d873bcfa02f70a60b85f4baad90a965b302b4c2be330e47952f6b`](https://github.com/eXPerience83/third-party-sources/blob/379295977d331d7d6a6828f912d20be8176f715f/manifests/debian-trixie-files-7133b770ff98.tsv) |
| 8 | [debian-trixie-files-23b19c69b6c0](https://github.com/eXPerience83/third-party-sources/releases/tag/debian-trixie-files-23b19c69b6c0) | [`a870b03620e80c9e3211191f5e81882016b0fa0fc99cd4ee94a56a434f536478`](https://github.com/eXPerience83/third-party-sources/blob/fc54150fcc1735595c7c3dec80b25c256ec565d7/manifests/debian-trixie-files-23b19c69b6c0.tsv) |
| 9 | [debian-trixie-files-113b4f56c4fa](https://github.com/eXPerience83/third-party-sources/releases/tag/debian-trixie-files-113b4f56c4fa) | [`58c9ec878864a2b9155937cbb074936f674ab6a1ec1e352bd48fbb5fb9aeec82`](https://github.com/eXPerience83/third-party-sources/blob/7c44dc79dee4f508fe6dbff8548e2bf3daa110a1/manifests/debian-trixie-files-113b4f56c4fa.tsv) |
| 10 | [debian-trixie-files-4fcf8aabfea3](https://github.com/eXPerience83/third-party-sources/releases/tag/debian-trixie-files-4fcf8aabfea3) | [`958414d2e09743a0e9b91d85b0a42fa2403cf593a8fba9bcd471af4d0bc78ede`](https://github.com/eXPerience83/third-party-sources/blob/85c83d5f137e55238a82ed002b474b92a9b540ae/manifests/debian-trixie-files-4fcf8aabfea3.tsv) |
| 11 | [debian-trixie-files-6b05d21f3ce8](https://github.com/eXPerience83/third-party-sources/releases/tag/debian-trixie-files-6b05d21f3ce8) | [`f610e9e08f2f5d56e3c365a002411cfbab0a26b94d784dd2e8e26f54ee2d9c21`](https://github.com/eXPerience83/third-party-sources/blob/ce557a1f8459a259430ceaa922b3513178b88608/manifests/debian-trixie-files-6b05d21f3ce8.tsv) |
| 2 | [debian-trixie-files-3d0f6fb5db46](https://github.com/eXPerience83/third-party-sources/releases/tag/debian-trixie-files-3d0f6fb5db46) | [`49f0e5eee8d6efacfdd2f84bb27c29e0fe2ad47a9c280304b35044aeedb362cc`](https://github.com/eXPerience83/third-party-sources/blob/97e6bae9fd2398af611fbd9aa4f0cc551c053e2d/manifests/debian-trixie-files-3d0f6fb5db46.tsv) |
| 5 | [debian-trixie-files-5981d11bfe8f](https://github.com/eXPerience83/third-party-sources/releases/tag/debian-trixie-files-5981d11bfe8f) | [`113104bbe98bd3c3af7286f7a3459a92f9a0fa642669dc0682b902184df9c5bb`](https://github.com/eXPerience83/third-party-sources/blob/0890b2bc5379a1810cdb933425a0596337127f9c/manifests/debian-trixie-files-5981d11bfe8f.tsv) |

### Earlier deliveries

Match the [four delivery records](https://github.com/eXPerience83/news-bulletin-playlist/issues/738#issuecomment-8123692748)
by index and AMD64 manifest. All four include shadow `1:4.17.4-2` in lot 1.
The candidate uses `1:4.17.5-0+deb13u1` from that same lot. Lot 2 provides
glibc `2.41-12+deb13u4` for Stable and Beta and `2.41-12+deb13u5` for
Edge on 4 December. Both use the original from lot 1. Edge on 15 December
and the candidate use `2.41-12+deb13u6`. Lot 5 preserves apt `3.0.3` for
Stable. Lots 2 and 5 are historical only.

Keep CPython 3.14.7 for Stable, 3.15.2 for Beta and Edge on 4 December,
and 3.15.3 for Edge on 15 December and the candidate. Use the [historical
reconciliation](https://github.com/eXPerience83/news-bulletin-playlist/issues/738#issuecomment-8131228532)
for the other ten source differences. The historical base-files and
ca-certificates source scope and the liblzma5 file scope still need review.
Stable requires a separate distribution decision.

**Publication hold.** Before distribution, verify anonymous access from the
GHCR offer to the matching digest, inventory, notices and sources. Confirm
the delivery terms, compatible library replacement and a working sqv relink.
Before authorizing a dispatch, the owner must decide how to verify access
for the exact digest. Edge and Stable can promote aliases in the same run
that writes the version reference. Beta writes its immutable reference in
that run. The workflows verify image identity. A recipient must also be
able to reach the matching materials anonymously from the offer.
A passing technical check alone gives no authority to publish.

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
- **Earlier local candidate from #773.** The [inventory](https://github.com/eXPerience83/news-bulletin-playlist/actions/runs/51526941566/artifacts/17744092206) and [scan](https://github.com/eXPerience83/news-bulletin-playlist/actions/runs/51526941566/artifacts/17743447898) identify `sha256:b0350d8108a0e82514f2913e3e749cf28acbd597b304d4bb5d7c80ec0dbd58fc` from `a7b9dee571bee2d90e40363c7cf93af902b90061`. Its tree matches the integrated #773 tree. The subsequent #774 changed only cover-rendering CI, its documentation and tests. The #773 candidate uses a different Python base and all four inherited layers differ from Edge. For current coverage use the [reviewed AMD64 inventory](#reviewed-debian-coverage-for-the-amd64-candidate).

The Edge and #773 reports show 88 Debian packages mapping to 62 source pairs. The version delta is `shadow` for `login.defs` and `passwd`. Edge uses `1:4.17.4-2` and the candidate uses `1:4.17.5-0+deb13u1`. Both installed notice paths in the candidate match the [earlier Debian copyright text](https://sources.debian.org/data/main/s/shadow/1%3A4.17.4-2/debian/copyright) with SHA-256 `305494b6f5f6bb65ead9160077d4fdf45ccdf06de7c958ff96f27a632b8729a3`. Preserve the notices and assess the GPL-covered files actually included. Keep the two source versions separate.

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
