#!/usr/bin/env bash
# Inspect the exact candidate without running its code in the trusted audit job.
set -euo pipefail
if [[ $# != 1 && ( $# != 2 || ${2:-} != publish ) ]]; then
  echo 'Usage: check-container-sources.sh IMAGE [publish]' >&2
  exit 2
fi
image=$1
guide=https://github.com/eXPerience83/news-bulletin-playlist/blob/main/docs/RELEASE_CHANNELS.md#container-sources-and-notices
[[ "$(docker image inspect "$image" --format '{{.Os}}/{{.Architecture}}')" == linux/amd64 ]]
[[ "$(docker image inspect "$image" --format '{{ index .Config.Labels "org.opencontainers.image.documentation" }}')" == "$guide" ]]
container=$(docker create --pull=never --entrypoint /bin/false "$image")
manifest=
cleanup() {
  docker rm -v "$container" >/dev/null
  if [[ -n "$manifest" ]]; then rm -f "$manifest"; fi
}
trap cleanup EXIT
read_file() {
  docker cp "$container:$1" - | tar -xOf - -- "${1##*/}"
}
read_file /usr/share/licenses/news-bulletin-playlist/THIRD_PARTY_NOTICES.txt | cmp - THIRD_PARTY_NOTICES.txt
sqv_sha256=48c720d78ad921e2f6d948ee4bf6d2e4bf5e2249e52a67a07f501c5a8b599815
read_file /usr/bin/sqv | sha256sum -c <(printf '%s  -\n' "$sqv_sha256")

# Local CI needs only the candidate. Publication also checks the three Debian releases and the CPython archive.
if [[ $# == 1 ]]; then
  exit 0
fi
manifest=$(mktemp)
check_release() {
  local tag=$1 hash=$2
  local repo=https://github.com/eXPerience83/third-party-sources
  curl -qfsSL --max-time 30 --max-filesize 65536 "$repo/releases/download/$tag/source-files.tsv" > "$manifest" || return 1
  sha256sum -c <<< "$hash  $manifest" || return 1
  curl -qfsS --max-time 30 --max-filesize 1048576 "https://api.github.com/repos/eXPerience83/third-party-sources/releases/tags/$tag" |
    jq -e --arg tag "$tag" --arg hash "$hash" --rawfile manifest "$manifest" '
      .tag_name == $tag and .draft == false and .prerelease == false and
      ([$manifest | split("\n")[:-1][] | split("\t") |
        {name: ("sha256-" + .[4]), size: (.[3] | tonumber), digest: ("sha256:" + .[4])}]
       + [{name:"source-files.tsv", size: ($manifest | length), digest: ("sha256:" + $hash)}]
       | sort_by(.name)) == ([.assets[] | select(.state == "uploaded") | {name, size, digest}] | sort_by(.name))
    ' >/dev/null || return 1
  echo "Verified release metadata for $tag"
}
check_release debian-trixie-files-3b883eea9080 2759db7fc602308ce6e6d5b3142888fcde4bf1dc9c851dff07a0a05874cde558
check_release debian-trixie-files-402445c469ed e0c4191b0de3bb3afb4fc469bd6401ac12c9f47dcd286de0d8d41aa1a0d49d94
check_release debian-trixie-files-1f72d0638d17 92b8eff1385dc12435db665aaf99965e7b9209da41da299d6e98770bb47cdd01

# Only the original CPython source is shared with the standalone Python builds.
curl -qfsS --max-time 30 --max-filesize 1048576 \
  https://api.github.com/repos/eXPerience83/third-party-sources/releases/tags/python-build-standalone-20261208 |
  jq -e '
    .tag_name == "python-build-standalone-20261208" and .draft == false and .prerelease == false and
    ([.assets[] | select(.name == "Python-3.15.3.tar.xz")] |
      length == 1 and .[0].state == "uploaded" and .[0].size == 26246652 and
      .[0].digest == "sha256:56662f9aa410e0477977b21dcda5f81884e5e0083c915e7259d2f4ccde4fb1a8")
  ' >/dev/null
