# CI Python dependency audit (#673)

The Python 3.15 CI installs and tests the project and public `dev` extra in one explicit uv environment. The audit captures that interpreter's installed distribution metadata after the test run, excluding exactly one first-party editable package, then scans the exact versioned inventory with the existing Trivy engine. No second dependency installation, lockfile migration or new scanner is introduced. Every installed direct/transitive dependency is listed, including pip if it is present; pip is not installed just to satisfy the audit. Coverage must match names and versions exactly, including packages without findings. The high/critical results are an initial baseline; malformed/incomplete evidence or scanner errors fail CI. The vulnerability findings are visible for triage before setting a new dev-only blocking threshold.

The existing required test job remains unfiltered for PRs; a weekly schedule also tests the currently resolved ranges and rechecks advisory data. uv applies the 72-hour `exclude-newer` cutoff during resolution, but there is no complete environment lock: the requirements snapshot is evidence, not a committed lockfile. No claim is made that this reproduces the exact dependencies of previously published containers. The separate image scans cover installed production libraries and OS packages. The transient PEP 517 build-isolation dependencies (e.g. Hatchling) are not necessarily installed in the CI environment; exact build-time inventory remains a distinct follow-up, not a reason to change build semantics prematurely. Trivy's `pip` type names the Python package ecosystem and is unchanged by the resolver migration. Renovate's vulnerabilityAlerts remains separate from ordinary 72-hour updates and has no automerge; actual alert-driven remediation still needs evidence.

Reference: https://trivy.dev/docs/latest/guide/coverage/language/python/

## Urgent dependency fixes

An urgent security fix may use uv's package-scoped `--exclude-newer-package
<package>=<RFC3339 timestamp>` override for that one reviewed resolution. Keep the global
`P3D` cutoff active. Record the exact package, fixed version, approved artifact timestamps,
transitive impact, reason and removal condition in the security PR; verify the resulting
installed inventory and CI. Do not retain a temporary override after the approved resolution.
Renovate does not create this local uv exception automatically. No standing exception is present.
