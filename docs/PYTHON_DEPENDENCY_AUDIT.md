# CI Python dependency audit (#673)

The Python 3.15 CI installs and tests the project and public `dev` extra in one explicit uv environment. The audit captures that interpreter's installed distribution metadata after the test run, excluding exactly one first-party editable package, then scans the exact versioned inventory with the existing Trivy engine. No second dependency installation, lockfile migration or new scanner is introduced. Every installed direct/transitive dependency is listed, including pip if it is present; pip is not installed just to satisfy the audit. Coverage must match names and versions exactly, including packages without findings. The high/critical results are an initial baseline; malformed/incomplete evidence or scanner errors fail CI. The vulnerability findings are visible for triage before setting a new dev-only blocking threshold.

The existing required test job remains unfiltered for PRs; a weekly schedule also tests the currently resolved ranges and rechecks advisory data. uv applies the 72-hour `exclude-newer` cutoff during resolution, but there is no complete environment lock: the requirements snapshot is evidence, not a committed lockfile. No claim is made that this reproduces the exact dependencies of previously published containers. The separate image scans cover installed production libraries and OS packages. The transient PEP 517 build-isolation dependencies (e.g. Hatchling) are not necessarily installed in the CI environment; exact build-time inventory remains a distinct follow-up, not a reason to change build semantics prematurely. Trivy's `pip` type names the Python package ecosystem and is unchanged by the resolver migration. Renovate's vulnerabilityAlerts remains separate from ordinary 72-hour updates and has no automerge; actual alert-driven remediation still needs evidence.

Reference: https://trivy.dev/docs/latest/guide/coverage/language/python/

## Urgent dependency fixes

An urgent security fix requires owner approval. For a local trial, uv supports a
package-scoped `--exclude-newer-package <package>=<RFC3339 timestamp>` override.
For the security PR, record the equivalent temporary `exclude-newer-package` inline
table under `[tool.uv]` in pyproject.toml, mapping only the approved package to
its approved absolute cutoff. Keep the global `P3D` cutoff active. Record the
fixed version, approved artifact timestamps, transitive impact, reason and removal
condition in the PR. Constrain the affected dependency to the approved fixed
version for the urgent resolution (including a temporary constraint for a
transitive dependency where necessary); verify the actual installed version in
the required CI inventory and its matching Trivy report before accepting the PR.
A local override or green CI alone is not evidence that the fix was installed.
The versioned cutoff also applies to other uv installations from this revision.
Review every affected dependency group (including Pillow in `cover-renderer`),
apply the fixed-version constraint to each affected resolution, and verify its
installed version separately before authorizing that workflow or its output.
The main CI inventory does not attest to the renderer or coverage environment.

Keep the temporary exception until the approved artifact is older than P3D and
CI on the removal PR, without the exception, confirms a corrected installed
version in the inventory and matching audit. Do not remove the fixed-version
constraint if doing so would permit a vulnerable resolution. Trivy findings are
reporting-only, so explicitly inspect the evidence. Renovate does not create
this uv exception automatically. No standing exception is present.
