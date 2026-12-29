#!/usr/bin/env bash
# Validate coverage before reporting or enforcing the publication policy.
set -euo pipefail

if [[ ( $# != 4 && $# != 5 ) || ( "$1" != baseline && "$1" != enforce ) ||
      ( $# == 5 && ( "$1" != enforce || "$5" != --recheck ) ) ]]; then
  echo 'Usage: check-image-vulnerabilities.sh baseline|enforce IMAGE REPORT.json EXPECTED_IMAGE_ID' >&2
  exit 2
fi
mode="$1"
image="$2"
report="$3"
if [[ ! "$4" =~ ^sha256:[a-f0-9]{64}$ ]] ||
  ! jq -es --arg id "$4" 'length == 1 and (.[0] | type == "object" and .Metadata.ImageID == $id)' "$report" >/dev/null; then
  echo 'ERROR: Trivy report does not identify the tested image' >&2
  exit 1
fi

# Historical releases predate some runtime dependencies. Only these immutable
# digests may use their own inventory, and only for read-only baseline scans.
jq -e --arg image "$image" --arg mode "$mode" '
  def python_package($name; $version):
    any(.Results[] | select(.Class == "lang-pkgs" and .Type == "python-pkg") | .Packages[]?;
        (.Name | ascii_downcase) == $name and ($version == "" or .Version == $version));
  def published_revision($digest; $revision; $version):
    $mode == "baseline" and
    $image == ("ghcr.io/experience83/news-bulletin-playlist@sha256:" + $digest) and
    .Metadata.ImageConfig.config.Labels["org.opencontainers.image.revision"] == $revision and
    python_package("news-bulletin-playlist"; $version);
  .SchemaVersion == 2 and .ArtifactType == "container_image" and
  .ArtifactName == $image and
  (if $image | contains("@sha256:") then (.Metadata.RepoDigests | index($image)) != null else true end) and
  (.Results | type == "array") and
  any(.Results[]; .Class == "os-pkgs" and (.Packages | type == "array" and length > 0)) and
  any(.Results[]; .Class == "lang-pkgs" and .Type == "python-pkg" and
      (.Packages | type == "array" and length > 0)) and
  ((python_package("babel"; "") and python_package("pillow"; "")) or
   published_revision("89125d411978be00d9303d0151b8b3b180093aa30fc970f9fdc3ff70b934844c";
                      "a2cbf55bb6523bcdec5038acf56a5e18dbf9f1c6"; "0.1.3") or
   (published_revision("be9fb38c10c3136bb5c3521e017331e3bc6b52bd8a903f04d0e5d649742bf5ec";
                       "fe54dc4d7f2e312380822e7d46250e0079b8c43c"; "0.3.0b1") and
    python_package("pillow"; "13.0.0"))) and
  all(.Results[]; (.Vulnerabilities == null or (.Vulnerabilities | type == "array"))) and
  all(.Results[] | .Vulnerabilities[]?;
      (.Severity == "HIGH" or .Severity == "CRITICAL") and
      (.VulnerabilityID | type == "string" and length > 0) and
      (.PkgName | type == "string" and length > 0) and
      (.InstalledVersion | type == "string" and length > 0) and
      (.FixedVersion == null or (.FixedVersion | type == "string")) and
      (.Status != "fixed" or ((.FixedVersion // "") | test("\\S"))))
' "$report" >/dev/null || { echo 'ERROR: incomplete or mismatched Trivy image report' >&2; exit 1; }

counts="$(jq -ces '
  if length != 1 or (.[0] | type != "object") then error("Expected one Trivy report") else .[0] end |
  [.Results[] | .Vulnerabilities[]?] | {
  high: (map(select(.Severity == "HIGH")) | length),
  fixable_high: (map(select(.Severity == "HIGH" and (.FixedVersion // "") != "")) | length),
  critical: (map(select(.Severity == "CRITICAL")) | length),
  fixable_critical: (map(select(.Severity == "CRITICAL" and (.FixedVersion // "") != "")) | length)
}' "$report")"
summary="$(jq -r '"High: \(.high); fixable high: \(.fixable_high); critical: \(.critical); fixable critical: \(.fixable_critical)"' <<<"$counts")"
printf '%s\n' "$summary"
if [[ -v GITHUB_STEP_SUMMARY && -n "$GITHUB_STEP_SUMMARY" ]]; then
  printf '### Image vulnerability audit (%s)\n\n%s\n' "$mode" "$summary" >> "$GITHUB_STEP_SUMMARY"
fi
total="$(jq -er '.high + .critical' <<<"$counts")"
critical="$(jq -er '.critical' <<<"$counts")"
if [[ ! "$total" =~ ^[0-9]+$ || ! "$critical" =~ ^[0-9]+$ ]]; then
  echo 'ERROR: invalid vulnerability counts' >&2
  exit 1
fi
if (( total > 0 )); then
  printf '::warning::Review the exact image scan. %s\n' "$summary" >&2
fi
if [[ "$mode" == enforce ]] && { (( critical > 0 )) ||
  [[ ${5:-} == --recheck && -e "${RUNNER_TEMP:?}/critical-admission.json" ]]; }; then
  if [[ -n ${CRITICAL_REVIEW_ISSUE:-} ]]; then
    python3 -I "$(dirname "$0")/critical_admission.py" "$image" "$report" "$4" "${5:-}"
    exit 0
  fi
  echo 'ERROR: critical vulnerabilities require an explicit publication decision' >&2
  exit 1
fi
