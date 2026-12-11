# Security checks and rollout (#673)

## Existing protection

- Native GitHub CodeQL (Python and Actions) remains the sole general-purpose SAST. Main currently requires CodeQL high-or-higher security alerts / errors, CI `test`, and `pr-secrets`. Do not add Semgrep or Opengrep.
- Gitleaks PR and historical scans remain unchanged; Renovate owns dependency update PRs. The November 28 native settings evidence in #673 is historical, not a certification of today's alert state.

## Workflow Security

- Actionlint validates all workflows, including expressions, using an explicit CLI release managed by Renovate. Embedded shell/Python lint is deliberately out of scope for this initial baseline.
- Zizmor uses the same SHA-pinned action and locked engine selection as Remote Dev Containers, with online audits (including known-vulnerable-actions), high severity / medium confidence, strict collection and read-only repository access. No PAT, package-write, SARIF upload, or ignored findings.
- PR, main push, manual and weekly runs are not path-filtered. Investigate actual findings and scanner errors; never suppress a finding just to make CI green. Only after exact-head CI and review should the owner add `actionlint` and `zizmor` to the main ruleset, without removing existing controls.

## Container evidence

- The existing Container job audits the already-built `news-bulletin-playlist:ci` candidate; no second build. Trivy produces an SPDX JSON SBOM and a high/critical OS and language-package report. Evidence checks for Babel/Pillow in the SBOM, OS and Python package coverage in the report, and records the image ID, source SHA and scanner/database metadata. Only public-image inventory, not application data or secrets, is uploaded; retention seven days.
- Vulnerability findings are baseline-only until reviewed; scanner/evidence failures remain errors. No publication gate or release workflow has been changed. A PR candidate report is not evidence about the digest actually deployed on TrueNAS or published to GHCR. Trivy covers installed runtime Python packages, not necessarily every dev/build dependency or untracked binary.

## Remaining rollout (in order)

1. Review exact-head Workflow Security and Container runs, triage findings and verify actual rule/engine version; verify online advisory checks and candidate evidence. Resolve genuine findings rather than weaken controls. Review independently before merge.
2. After main verification, make unfiltered workflow-security checks required using authorized repository settings. Keep CodeQL, test and pr-secrets.
3. Establish the fixable-critical image policy from observed evidence, then apply it to the exact candidate in publication workflows without changing triggers, authorization, channel semantics or rebuilding unnecessarily. Verify SBOM and runtime dependency coverage.
4. Add periodic published-image reanalysis with immutable digest evidence (edge first, other currently published supported channels after confirming availability), preferably one bounded security issue as in Remote Dev Containers. Do not equate scanning main with scanning published artifacts. Confirm notification behavior and audit tool/database failures.
5. Review development/build dependency coverage against actual installed Python environments, including transitive dependencies; use a dedicated audit only where Trivy/Dependabot coverage is insufficient. Verify Renovate alert-driven remediation without ordinary cooldown.
6. Record final evidence in #673 and the portfolio policy; no runtime, license, production, Spotify, deployment, or release trigger changes as part of this rollout.

Reference: [Trivy Python coverage](https://trivy.dev/docs/latest/guide/coverage/language/python/) and [zizmor audits](https://docs.zizmor.sh/audits/).
