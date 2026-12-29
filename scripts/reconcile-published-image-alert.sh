#!/usr/bin/env bash
# Called only by the trusted main scheduled/manual rescan reconciliation job.
set -euo pipefail
umask 077
# Partial reruns can retain outputs from a previous audit attempt.
if [[ ! "${SCAN_ATTEMPT:-}" =~ ^[1-9][0-9]*$ || "$SCAN_ATTEMPT" != "${GITHUB_RUN_ATTEMPT:-}" ]]; then
  echo "ERROR: audit counts are not from this run attempt; re-run all jobs for fresh evidence." >&2
  exit 1
fi
: "$GITHUB_REPOSITORY" "$GITHUB_RUN_ID" "$IMAGE_REF" "$HIGH" "$FIXABLE_HIGH" "$CRITICAL" "$FIXABLE_CRITICAL"
[[ "$FINGERPRINT" =~ ^[0-9a-f]{64}$ && "$CHANNEL" =~ ^(edge|beta|stable)$ ]]
[[ "$GITHUB_REPOSITORY" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ && "$GITHUB_RUN_ID" =~ ^[0-9]+$ ]]
[[ "$IMAGE_REF" =~ ^ghcr\.io/experience83/news-bulletin-playlist@sha256:[a-f0-9]{64}$ ]]
for count in "$HIGH" "$FIXABLE_HIGH" "$CRITICAL" "$FIXABLE_CRITICAL" "$KNOWN"; do
  [[ "$count" =~ ^(0|[1-9][0-9]{0,8})$ ]] || exit 1
done
(( FIXABLE_HIGH <= HIGH && FIXABLE_CRITICAL <= CRITICAL && KNOWN <= HIGH + CRITICAL ))
title='[security] published image vulnerability alert'
if [[ "$CHANNEL" != edge ]]; then title="$title ($CHANNEL)"; fi
marker='<!-- news-bulletin-playlist-periodic-rescan-alert -->'
identity="<!-- review-fingerprint:$FINGERPRINT -->"
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
body="$scratch/body.md"
{
  printf '%s\n\n' "$marker"
  printf '%s\n\n' "$identity"
  printf 'Published AMD64 security rescan for %s.\n\n' "$CHANNEL"
  printf -- '- Exact image: %s\n' "$IMAGE_REF"
  printf -- '- High: %s (%s fixable)\n' "$HIGH" "$FIXABLE_HIGH"
  printf -- '- Critical: %s (%s fixable)\n' "$CRITICAL" "$FIXABLE_CRITICAL"
  printf -- '- Findings in the CISA KEV catalog: %s\n' "$KNOWN"
  printf -- '- Scan and evidence: https://github.com/%s/actions/runs/%s/attempts/%s\n\n' "$GITHUB_REPOSITORY" "$GITHUB_RUN_ID" "$SCAN_ATTEMPT"
  printf 'The report covers high and critical findings. A failed or incomplete scan cannot close the alert.\n'
} > "$body"

# Match the exact title and marker and require the GitHub Actions bot identity.
# Never alter a human issue or pick between duplicate candidates.
issues="$(gh api --paginate "repos/$GITHUB_REPOSITORY/issues?state=all&per_page=100" | jq -ecs --arg title "$title" '
  if length > 0 and all(.[];
    type == "array" and all(.[];
      type == "object" and
      (.title | type == "string" and length > 0) and
      (.number | type == "number" and . > 0 and . == floor) and
      (.pull_request | . == null or type == "object")
    )
  ) then add | map(select(.pull_request == null and .title == $title))
  else error("Invalid issue listing")
  end
')"
count="$(jq -er 'length' <<<"$issues")"
if (( count > 1 )); then
  echo 'ERROR: ambiguous duplicate published-image alert' >&2
  exit 1
fi
number=""
state=""
if (( count == 1 )); then
  jq -e --arg marker "$marker" '.[0] | .user.login == "github-actions[bot]" and ((.body // "") | contains($marker))' <<<"$issues" >/dev/null
  number="$(jq -er '.[0].number' <<<"$issues")"
  state="$(jq -er '.[0].state' <<<"$issues")"
  [[ "$number" =~ ^[1-9][0-9]*$ && ( "$state" == open || "$state" == closed ) ]]
fi
if (( HIGH + CRITICAL == 0 )) && [[ "$state" != open ]]; then
  echo 'No open actionable vulnerability alert; nothing to change.'
  exit 0
fi
if [[ -z "$number" ]]; then
  printf '\n@eXPerience83 Review the new or changed findings for %s.\n' "$CHANNEL" >> "$body"
  gh issue create --repo "$GITHUB_REPOSITORY" --title "$title" --body-file "$body"
  exit 0
fi
if [[ "$state" == closed ]]; then
  gh issue reopen "$number" --repo "$GITHUB_REPOSITORY"
fi

# If a notification succeeded but the following edit failed, the body alone
# cannot distinguish a retry from an intervening finding or a recurrence.
previous="$(jq -c '.[0].body' <<<"$issues" | sha256sum | cut -d' ' -f1)"
pending="$(gh api --paginate --slurp "repos/$GITHUB_REPOSITORY/issues/$number/comments?per_page=100" |
  jq -r --arg previous "$previous" '
    if length > 0 and all(.[]; type == "array") then
      [ .[][] | select(.user.login == "github-actions[bot]")
        | .body | capture("<!-- rescan-delivery:" + $previous + ":(?<id>[a-f0-9]{64}) -->").id
      ] | last // "none"
    else error("Incomplete comment history") end')"
[[ "$pending" == none || "$pending" =~ ^[0-9a-f]{64}$ ]]
if [[ "$pending" == none ]] && jq -e --arg identity "$identity" '.[0].body | contains($identity)' \
    <<<"$issues" >/dev/null; then
  echo 'The digest and findings are already recorded.'
else
  if [[ "$pending" != "$FINGERPRINT" ]]; then
    change='Findings changed'
    if (( HIGH + CRITICAL == 0 )); then change='No HIGH or CRITICAL findings remain in the scan'; fi
    gh issue comment "$number" --repo "$GITHUB_REPOSITORY" \
      --body "@eXPerience83 $change for $CHANNEL. Review run $GITHUB_RUN_ID. <!-- rescan-delivery:$previous:$FINGERPRINT -->"
  fi
  gh issue edit "$number" --repo "$GITHUB_REPOSITORY" --body-file "$body"
fi
if (( HIGH + CRITICAL == 0 )); then
  gh issue close "$number" --repo "$GITHUB_REPOSITORY" --reason completed
fi
