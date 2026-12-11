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
  cat "$FIXTURE"
elif [[ "$1" == issue ]]; then
  printf '%s\n' "$2" >> "$TRACE"
else
  exit 90
fi
SH
chmod 700 "$scratch/bin/gh"
export PATH="$scratch/bin:$PATH"
export GITHUB_REPOSITORY=fixture/repository GITHUB_RUN_ID=123
export GITHUB_RUN_ATTEMPT=2 SCAN_ATTEMPT=2
export API_TRACE="$scratch/api-trace"
export IMAGE_REF="ghcr.io/experience83/news-bulletin-playlist@sha256:$(printf 'a%.0s' {1..64})"
export HIGH=3 FIXABLE_HIGH=1 CRITICAL=1 FIXABLE_CRITICAL=1
export FIXTURE="$scratch/issues.json" TRACE="$scratch/trace"
run() { bash "$root/reconcile-published-image-alert.sh"; }
reject() { if run; then echo 'ERROR: expected rejection' >&2; exit 1; fi; }
title='[security] published image vulnerability alert'
marker='<!-- news-bulletin-playlist-periodic-rescan-alert -->'
printf '[]\n' > "$FIXTURE"
run
[[ "$(cat "$TRACE")" == create ]]
rm "$TRACE"
jq -n --arg title "$title" --arg marker "$marker" '[{number:42,title:$title,body:$marker,state:"open",user:{login:"github-actions[bot]"}}]' > "$FIXTURE"
run
[[ "$(cat "$TRACE")" == edit ]]
rm "$TRACE"
jq '.[0].state="closed"' "$FIXTURE" > "$scratch/closed"
mv "$scratch/closed" "$FIXTURE"
run
[[ "$(cat "$TRACE")" == $'edit\nreopen' ]]
rm "$TRACE"
export FIXABLE_CRITICAL=0
run
[[ ! -e "$TRACE" ]]
jq '.[0].state="open"' "$FIXTURE" > "$scratch/open"
mv "$scratch/open" "$FIXTURE"
run
[[ "$(cat "$TRACE")" == cp "$FIXTURE" "$scratch/original"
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
edit\nclose' ]]
rm "$TRACE" "$API_TRACE"
# Old clean counts cannot close an alert during a partial rerun.
for attempt in 1 3 '' invalid; do
  export SCAN_ATTEMPT="$attempt"
  reject
  [[ ! -e "$TRACE" && ! -e "$API_TRACE" ]]
done
export SCAN_ATTEMPT=2
cp "$FIXTURE" "$scratch/original"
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
