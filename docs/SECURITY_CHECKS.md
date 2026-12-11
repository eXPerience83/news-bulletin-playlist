# Security checks and rollout (#673)

## Existing protection

- Native GitHub CodeQL (Python and Actions) remains the sole general-purpose SAST. Main currently requires CodeQL high-or-higher security alerts / errors, CI `test`, and `pr-secrets`. Do not add Semgrep or Opengrep.
- Gitleaks PR and historical scans remain unchanged; Renovate owns dependency update PRs. The November 28 native settings evidence in #673 is historical, not a certification of today's alert state.

## Workflow Security

- Actionlint validates all workflows, including expressions, using an explicit CLI release managed by Renovate. Embedded shell/Python lint is deliberately out of scope for this initial baseline.
- Zizmor uses the same SHA-pinned action and locked engine selection as Remote Dev Containers, with online audits (including known-vulnerable-actions), high severity / medium confidence, strict collection and read-only repository access. No PAT, package-write or SARIF upload. The sole inline exception is `dangerous-triggers` on the owner-only candidate dispatcher's `issue_comment`: no checkout, no cache access, exact SHA and owner validation, and independent worker authorization with isolated publication. This is a bounded risk acceptance, not proof the trigger is inherently safe; re-review if that contract changes. Actionlint v1.7.12 cannot parse GitHub's documented `cache-mode`; `.github/actionlint.yaml` ignores only that exact unknown-key diagnostic in the two candidate workflows. Preserve cache isolation; remove the compatibility exception once supported upstream.
- PR, main push, manual and weekly runs are not path-filtered. Investigate actual findings and scanner errors; never suppress a finding just to make CI green. Only after exact-head CI and review should the owner add `actionlint` and `zizmor` to the main ruleset, without removing existing controls.

## Container evidence

- The existing Container job audits the already-built `news-bulletin-playlist:ci` candidate; no second build. Trivy produces an SPDX JSON SBOM and a high/critical OS and language-package report. Evidence checks for Babel/Pillow in the SBOM, OS and Python package coverage in the report, and records the image ID, source SHA and scanner/database metadata. Only public-image inventory, not application data or secrets, is uploaded; retention seven days.
- Vulnerability findings are baseline-only until reviewed; scanner/evidence failures remain errors. No publication gate or release workflow behavior has been changed. The shared audit checker validates report identity, nonempty OS/Python inventories and Babel/Pillow coverage, and distinguishes baseline reporting from enforce mode. Synthetic fixtures exercise clean, unfixed/fixable critical, wrong-image, incomplete and invalid reports. A PR candidate report is not evidence about the digest actually deployed on TrueNAS or published to GHCR. Trivy covers installed runtime Python packages, not necessarily every dev/build dependency or untracked binary.

## Remaining rollout (in order)

1. Review exact-head Workflow Security and Container runs, triage findings and verify actual rule/engine version; verify online advisory checks and candidate evidence. Resolve genuine findings rather than weaken controls. Review independently before merge.
2. After main verification, make unfiltered workflow-security checks required using authorized repository settings. Keep CodeQL, test and pr-secrets.
3. Establish the fixable-critical image policy from observed evidence, then apply it to the exact candidate in publication workflows without changing triggers, authorization, channel semantics or rebuilding unnecessarily. Verify SBOM and runtime dependency coverage.
4. Validate the prepared weekly published-edge rescan: resolve the public edge-amd64 digest, pull and scan the exact Linux AMD64 image with Trivy, retain bounded evidence, fail on fixable critical findings for main scheduled/manual runs. The PR test is baseline-only and read-only; no issue writes or deployment. Confirm notification behavior and audit tool/database failures, then consider other supported channels and a single bounded security issue as in Remote Dev Containers.
5. Review development/build dependency coverage against actual installed Python environments, including transitive dependencies; use a dedicated audit only where Trivy/Dependabot coverage is insufficient. Verify Renovate alert-driven remediation without ordinary cooldown.
6. Record final evidence in #673 and the portfolio policy; no runtime, license, production, Spotify, deployment, or release trigger changes as part of this rollout.

Reference: [Trivy Python coverage](https://trivy.dev/docs/latest/guide/coverage/language/python/) and [zizmor audits](https://docs.zizmor.sh/audits/).

## First CI evidence and integration hold

On 2026-12-09, PR #747's initial candidate Container, CI and Gitleaks jobs succeeded. Workflow Security failed on Actionlint's unsupported cache-mode key (five diagnostics) and Zizmor's generic dangerous-triggers finding on the pre-existing owner-authorized dispatcher. The narrow exceptions above preserve the security controls and leave all other findings enabled. The new shared coverage checker and scheduled rescan still require exact-head CI evidence. Hold this PR on its own branch until the owner completes the visual work in the other PR; rebase only afterward and revalidate all checks. No change to production or publication triggers. CodeRabbit full review and required ruleset changes remain pending.
