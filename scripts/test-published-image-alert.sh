#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")" && pwd)"
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
mkdir "$scratch/bin"
cat > "$scratch/bin/gh" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
if [[ "$1" == api ]]; then
  touch "$API_TRACE"
  if [[ "$*" == *"/comments?"* ]]; then
    jq -s '[.]' "$DELIVERIES"
  else
    cat "$FIXTURE"
  fi
elif [[ "$1" == issue ]]; then
  printf '%s\n' "$2" >> "$TRACE"
  if [[ "$2" == comment && "${FAIL_COMMENT:-}" == yes ]]; then exit 1; fi
  if [[ "$2" == comment ]]; then
    jq -nc --arg body "$7" '{user:{login:"github-actions[bot]"},body:$body}' >> "$DELIVERIES"
  fi
  if [[ "$2" == edit && "${PERSIST:-}" == yes ]]; then
    [[ "${FAIL_EDIT:-}" != yes && "$6" == --body-file ]]
    jq --rawfile body "$7" '.[0].body = $body' "$FIXTURE" > "$FIXTURE.next"
    mv "$FIXTURE.next" "$FIXTURE"
  fi
else
  exit 90
fi
SH
chmod 700 "$scratch/bin/gh"
export PATH="$scratch/bin:$PATH"
export GITHUB_REPOSITORY=fixture/repository GITHUB_RUN_ID=123
export GITHUB_RUN_ATTEMPT=2 SCAN_ATTEMPT=2
export API_TRACE="$scratch/api-trace"
IMAGE_REF="ghcr.io/experience83/news-bulletin-playlist@sha256:$(printf 'a%.0s' {1..64})"
export IMAGE_REF
export HIGH=3 FIXABLE_HIGH=1 CRITICAL=1 FIXABLE_CRITICAL=1
FINGERPRINT="$(printf 'b%.0s' {1..64})"
export CHANNEL=edge KNOWN=0 FINGERPRINT
export FIXTURE="$scratch/issues.json" TRACE="$scratch/trace"
export DELIVERIES="$scratch/comments"
: > "$DELIVERIES"
run() { bash "$root/reconcile-published-image-alert.sh"; }
reject() { if run; then echo 'ERROR: expected rejection' >&2; exit 1; fi; }
title='[security] published image vulnerability alert'
marker='<!-- news-bulletin-playlist-periodic-rescan-alert -->'
printf '[]\n' > "$FIXTURE"
run
[[ "$(cat "$TRACE")" == create ]]
rm "$TRACE"
jq -n --arg title "$title" --arg marker "$marker" '[{number:42,title:$title,body:$marker,state:"open",user:{login:"github-actions[bot]"}}]' > "$FIXTURE"
FAIL_COMMENT=yes reject
[[ "$(cat "$TRACE")" == comment ]]
rm "$TRACE"
run
[[ "$(cat "$TRACE")" == $'comment\nedit' ]]
rm "$TRACE"
: > "$DELIVERIES"
jq '.[0].state="closed"' "$FIXTURE" > "$scratch/closed"
mv "$scratch/closed" "$FIXTURE"
run
[[ "$(cat "$TRACE")" == $'reopen\ncomment\nedit' ]]
rm "$TRACE"
: > "$DELIVERIES"
export FIXABLE_CRITICAL=0 HIGH=0 FIXABLE_HIGH=0
run
[[ "$(cat "$TRACE")" == $'reopen\ncomment\nedit' ]]
rm "$TRACE"
export CRITICAL=0
FINGERPRINT="$(printf 'd%.0s' {1..64})"
run
[[ ! -e "$TRACE" ]]
jq '.[0].state="open"' "$FIXTURE" > "$scratch/open"
mv "$scratch/open" "$FIXTURE"
run
[[ "$(cat "$TRACE")" == $'comment\nedit\nclose' ]]
grep -Fq '@eXPerience83 No HIGH or CRITICAL findings remain in the scan' "$DELIVERIES"
: > "$DELIVERIES"
rm "$TRACE" "$API_TRACE"
# Old clean counts cannot close an alert during a partial rerun.
for attempt in 1 3 '' invalid; do
  export SCAN_ATTEMPT="$attempt"
  reject
  [[ ! -e "$TRACE" && ! -e "$API_TRACE" ]]
done
export SCAN_ATTEMPT=2
cp "$FIXTURE" "$scratch/original"
# Malformed pages must never be treated as an empty issue listing.
export FIXABLE_CRITICAL=1 CRITICAL=1
for page in '{}' '[{}]' 'null' '' '[{"title":"other","number":0}]' \
  '[{"title":"other","number":42,"pull_request":false}]'; do
  printf '%s\n' "$page" > "$FIXTURE"
  reject
  [[ ! -e "$TRACE" ]]
done
# Every page must be valid; a valid empty page cannot mask a bad one.
printf '[]\n[{}]\n' > "$FIXTURE"
reject
[[ ! -e "$TRACE" ]]
# A valid paginated result retains the alert from the later page.
{ printf '[]\n'; cat "$scratch/original"; } > "$FIXTURE"
run
[[ "$(cat "$TRACE")" == $'comment\nedit' ]]
rm "$TRACE"
: > "$DELIVERIES"
cp "$scratch/original" "$FIXTURE"
export HIGH=1 KNOWN=1 CRITICAL=0 FIXABLE_CRITICAL=0
run
[[ "$(cat "$TRACE")" == $'comment\nedit' ]]
rm "$TRACE"
: > "$DELIVERIES"
jq --arg identity "<!-- review-fingerprint:$FINGERPRINT -->" '.[0].body += $identity' "$scratch/original" > "$FIXTURE"
run
[[ ! -e "$TRACE" ]]
jq '.[0].state="closed"' "$FIXTURE" > "$scratch/closed"
mv "$scratch/closed" "$FIXTURE"
run
[[ "$(cat "$TRACE")" == reopen ]]
rm "$TRACE"
jq '.[0].state="open"' "$FIXTURE" > "$scratch/open"
mv "$scratch/open" "$FIXTURE"
FINGERPRINT="$(printf 'c%.0s' {1..64})"
run
[[ "$(cat "$TRACE")" == $'comment\nedit' ]]
rm "$TRACE"
export PERSIST=yes
for retry in yes no; do
  : > "$DELIVERIES"
  first="$(printf 'a%.0s' {1..64})"
  second="$(printf 'b%.0s' {1..64})"
  jq --arg id "$first" '.[0].body += ("<!-- review-fingerprint:" + $id + " -->")' "$scratch/original" > "$FIXTURE"
  FINGERPRINT="$second"
  GITHUB_RUN_ID=124
  FAIL_EDIT=yes reject
  [[ "$(cat "$TRACE")" == $'comment\nedit' ]]
  rm "$TRACE"
  if [[ "$retry" == yes ]]; then
    run
    [[ "$(cat "$TRACE")" == edit ]]
    grep -Fq "review-fingerprint:$second" "$FIXTURE"
    rm "$TRACE"
  fi
  for FINGERPRINT in "$first" "$second"; do
    (( GITHUB_RUN_ID += 1 ))
    run
    [[ "$(cat "$TRACE")" == $'comment\nedit' ]]
    grep -Fq "review-fingerprint:$FINGERPRINT" "$FIXTURE"
    rm "$TRACE"
  done
  run
  [[ ! -e "$TRACE" ]]
  [[ "$(wc -l < "$DELIVERIES")" == 3 ]]
done
unset PERSIST
export HIGH=0 KNOWN=0 CRITICAL=1
export FIXABLE_CRITICAL=0
jq '.[0].user.login="human"' "$scratch/original" > "$FIXTURE"
reject
[[ ! -e "$TRACE" ]]
jq '. + .' "$scratch/original" > "$FIXTURE"
reject
[[ ! -e "$TRACE" ]]
cp "$scratch/original" "$FIXTURE"
export FIXABLE_CRITICAL=2
reject
[[ ! -e "$TRACE" ]]
export FIXABLE_CRITICAL=1 IMAGE_REF=invalid
reject
[[ ! -e "$TRACE" ]]
echo 'Published-image alert fixtures passed.'
