# Security checks and rollout (#673)

## Existing protection

- Native GitHub CodeQL (Python and Actions) remains the sole general-purpose SAST. The active main ruleset (24942450, verified 2026-12-12) requires CodeQL high-or-higher security alerts / errors, CI `test`, `pr-secrets`, `actionlint`, and `zizmor`, with strict freshness and resolved review threads. Do not add Semgrep or Opengrep.
- Gitleaks PR and historical scans remain unchanged; Renovate owns dependency update PRs. The November 28 native settings evidence in #673 is historical, not a certification of today's alert state.

## Workflow Security

- Actionlint validates all workflows, including expressions, using an explicit CLI release managed by Renovate. Embedded shell/Python lint is deliberately out of scope for this initial baseline.
- Zizmor uses the same SHA-pinned action and locked engine selection as Remote Dev Containers, with online audits (including known-vulnerable-actions), high severity / medium confidence, strict collection and read-only repository access. No PAT, package-write or SARIF upload. The sole inline exception is `dangerous-triggers` on the owner-only candidate dispatcher's `issue_comment`: no checkout, no cache access, exact SHA and owner validation, and independent worker authorization with isolated publication. This is a bounded risk acceptance, not proof the trigger is inherently safe; re-review if that contract changes. Actionlint v1.7.12 cannot parse GitHub's documented `cache-mode`; `.github/actionlint.yaml` ignores only that exact unknown-key diagnostic in the two candidate workflows. Preserve cache isolation; remove the compatibility exception once supported upstream.
- PR, main push, manual and weekly runs are not path-filtered. Investigate actual findings and scanner errors; never suppress a finding just to make CI green. The owner has added `actionlint` and `zizmor` to the active main ruleset after exact-head CI and review; existing controls are retained.

## Container evidence

- The existing Container job audits the already-built `news-bulletin-playlist:ci` candidate; no second build. Trivy produces an SPDX JSON SBOM and a high/critical OS and language-package report. Evidence checks for Babel/Pillow in the SBOM, OS and Python package coverage in the report, and records the image ID, source SHA and scanner/database metadata (`trivy version --format json`, using the same explicitly selected job-local cache directory; require nonempty vulnerability DB version and timestamps). Only public-image inventory, not application data or secrets, is uploaded; retention seven days. The same DB evidence contract applies to edge/beta publication and published-image rescans. `cache: false` remains in effect; the runner-local directory is not restored or persisted between jobs.
- The verified first baseline had zero critical findings. Container now enforces the fixable-critical policy; high and unfixed critical findings are reported, not automatically blocked. Scanner/evidence failures remain errors. Edge and beta publication candidates have an integrated gate before registry login, using the same exact already-built image and shared checker; no publication trigger, authorization, channel or cache-mode change. The shared audit checker validates report identity, nonempty OS/Python inventories and Babel/Pillow coverage, and distinguishes baseline reporting from enforce mode. Synthetic fixtures exercise clean, unfixed/fixable critical, wrong-image, incomplete and invalid reports. A PR candidate report is not evidence about the digest actually deployed on TrueNAS or published to GHCR. Trivy covers installed runtime Python packages, not necessarily every dev/build dependency or untracked binary.

## Integrated publication and dependency controls

- Stable and reviewed PR candidate protection is integrated (#752). Stable obtains the checker from the executing trusted workflow SHA in main history; older tags retain historical workflow definitions. The reviewed candidate worker audits in a read-only job, verifies the same-attempt transfer and exact report image ID, and permits publication only for the audited digest/image ID. No changes to owner authorization or publication triggers. Actual publication acceptance is separate.
- The weekly published Edge AMD64 rescan and single issue reconciliation are integrated (#753). Main scheduled/manual runs enforce fixable-critical findings and reconcile one bot-owned alert using validated current-attempt counts; PR runs remain read-only. See [PUBLISHED_IMAGE_ALERTS.md](PUBLISHED_IMAGE_ALERTS.md).
- Python CI audits the exact installed dependency inventory with Trivy after the existing tests (#754). Findings are a baseline; malformed evidence or scanner failure fails CI. See [PYTHON_DEPENDENCY_AUDIT.md](PYTHON_DEPENDENCY_AUDIT.md). Transient build-isolation dependencies are not covered by this claim.
- Renovate owns updates. Do not duplicate SAST, introduce new scanners without demonstrated gaps, or weaken security checks to obtain green CI.

## Consolidated evidence (2026-12-12)

| PR | Merged commit | Scope |
| --- | --- | --- |
| #747 | `4e52f39b` | Workflow Security, container SBOM/Trivy, Edge/Beta gates and rescan |
| #752 | `247c3a1` | Stable and reviewed candidate publication gates |
| #753 | `5633a7c` | Single periodic published-image alert |
| #754 | `8801d21` | Actual installed Python CI dependency audit |

All four PRs passed exact-head checks and independent CodeRabbit review before merge. Main `8801d21` passed [CI](https://github.com/eXPerience83/news-bulletin-playlist/actions/runs/48910308822) (3,629 tests and Python audit artifact 16588713838), [Workflow Security](https://github.com/eXPerience83/news-bulletin-playlist/actions/runs/48910308833) and [CodeQL](https://github.com/eXPerience83/news-bulletin-playlist/actions/runs/48910308345). The owner enabled both additional required checks; the active ruleset was verified. PR secret checks remain unfiltered and required on PRs.

Historical baseline: Trivy 0.70.0 reported 48 HIGH / 0 CRITICAL findings on the candidate and 61 HIGH / 0 CRITICAL on the then-published Edge digest. The later candidate evidence from run 48757964383 reported one fixable HIGH finding, attributed to setuptools in pip's vendor SBOM. These are historical findings, not current image or advisory certification. See #673 for full review history and exact evidence.

## Operational acceptance and residual work

Implementation is complete. Track all remaining acceptance and triage in [#756](https://github.com/eXPerience83/news-bulletin-playlist/issues/756): normal authorized publication gates, first scheduled rescan and alert lifecycle, current native security settings and alerts, Renovate remediation, high finding triage and transient build dependencies. Do not manufacture publications or vulnerabilities to close follow-up work. No live publication, deployment or Spotify changes were dispatched by this rollout.

Reference: [Trivy Python coverage](https://trivy.dev/docs/latest/guide/coverage/language/python/) and [zizmor audits](https://docs.zizmor.sh/audits/).
