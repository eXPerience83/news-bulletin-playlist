#!/usr/bin/env bash
# Validate coverage before reporting or enforcing the publication policy.
set -euo pipefail

if [[ $# != 4 || ( "$1" != baseline && "$1" != enforce ) ]]; then
  echo 'Usage: check-image-vulnerabilities.sh baseline|enforce IMAGE REPORT.json EXPECTED_IMAGE_ID' >&2
  exit 2
fi
mode="$1"
image="$2"
report="$3"
if [[ ! "$4" =~ ^sha256:[a-f0-9]{64}$ ]] ||
  ! jq -e --arg id "$4" '.Metadata.ImageID == $id' "$report" >/dev/null; then
  echo 'ERROR: Trivy report does not identify the tested image' >&2
  exit 1
fi

jq -e --arg image "$image" '
  .SchemaVersion == 2 and .ArtifactType == "container_image" and
  .ArtifactName == $image and
  (if $image | contains("@sha256:") then (.Metadata.RepoDigests | index($image)) != null else true end) and
  (.Results | type == "array") and
  any(.Results[]; .Class == "os-pkgs" and (.Packages | type == "array" and length > 0)) and
  any(.Results[]; .Class == "lang-pkgs" and .Type == "python-pkg" and
      (.Packages | type == "array" and length > 0)) and
  any(.Results[] | select(.Class == "lang-pkgs" and .Type == "python-pkg") | .Packages[]?;
      (.Name | ascii_downcase) == "babel") and
  any(.Results[] | select(.Class == "lang-pkgs" and .Type == "python-pkg") | .Packages[]?;
      (.Name | ascii_downcase) == "pillow") and
  all(.Results[]; (.Vulnerabilities == null or (.Vulnerabilities | type == "array"))) and
  all(.Results[] | .Vulnerabilities[]?;
      (.Severity == "HIGH" or .Severity == "CRITICAL") and
      (.VulnerabilityID | type == "string" and length > 0) and
      (.PkgName | type == "string" and length > 0) and
      (.InstalledVersion | type == "string" and length > 0) and
      (.FixedVersion == null or (.FixedVersion | type == "string")) and
      (.Status != "fixed" or ((.FixedVersion // "") | test("\\S"))))
' "$report" >/dev/null || { echo 'ERROR: incomplete or mismatched Trivy image report' >&2; exit 1; }

counts="$(jq -c '[.Results[] | .Vulnerabilities[]?] | {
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
if [[ "$mode" == baseline ]] && (( $(jq -r '.high + .critical' <<<"$counts") > 0 )); then
  printf '::warning::Review the exact image scan. %s\n' "$summary" >&2
fi
if [[ "$mode" == enforce ]] && (( $(jq -r '.critical' <<<"$counts") > 0 )); then
  echo 'ERROR: critical vulnerabilities require an explicit publication decision' >&2
  exit 1
fi
