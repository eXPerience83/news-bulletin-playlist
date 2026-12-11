#!/usr/bin/env bash
# Validate coverage before reporting or enforcing the fixable-critical policy.
set -euo pipefail

if [[ $# != 3 || ( "$1" != baseline && "$1" != enforce ) ]]; then
  echo 'Usage: check-image-vulnerabilities.sh baseline|enforce IMAGE REPORT.json' >&2
  exit 2
fi
mode="$1"
image="$2"
report="$3"

jq -e --arg image "$image" '
  (.SchemaVersion | type == "number") and
  .ArtifactName == $image and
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
      (.Severity | type == "string") and ((.FixedVersion // "") | type == "string"))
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
if [[ "$mode" == enforce ]] && (( $(jq -r '.fixable_critical' <<<"$counts") > 0 )); then
  echo 'ERROR: fixable critical vulnerabilities detected' >&2
  exit 1
fi
