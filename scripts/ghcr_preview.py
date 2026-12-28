"""Read-only inventory of this repository's GHCR versions. No apply mode or approval hash."""

import base64
import collections
import hashlib
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

OWNER = "eXPerience83"
REPO = "news-bulletin-playlist"
IMAGE = f"experience83/{REPO}"
REGISTRY = f"https://ghcr.io/v2/{IMAGE}"
API = f"https://api.github.com/repos/{OWNER}/{REPO}"
VERSIONS = f"https://api.github.com/users/{OWNER}/packages/container/{REPO}/versions"
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
SHA = re.compile(r"sha-([0-9a-f]{40})")
PR = re.compile(r"candidate-pr-([1-9][0-9]*)-([0-9a-f]{12})")
VERSION = re.compile(r"v\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?|beta-\d[\w.]*-[a-f0-9]{40}")
ALIASES = {
    "latest",
    "stable",
    "stable-amd64",
    "beta",
    "beta-amd64",
    "edge",
    "edge-amd64",
    "dev",
    "dev-amd64",
}
INDEX = {
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
}
MANIFEST = {
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def require(condition, label):
    if not condition:
        raise ValueError(label)


def get(url, auth, *, missing=False):
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": auth,
            "Accept": ", ".join(
                sorted(INDEX | MANIFEST | {"application/json", "application/vnd.github+json"})
            ),
        },
    )
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=30) as reply:
            data = reply.read(4 * 1024**2 + 1)
            require(len(data) <= 4 * 1024**2, "Response too large")
            return data, reply.headers.get("Link", "")
    except urllib.error.HTTPError as error:
        if missing and error.code == 404:
            return None, ""
        raise ValueError(f"GHCR preview HTTP {error.code}") from None
    except OSError, urllib.error.URLError:
        raise ValueError("GHCR preview request failed") from None


def pages(url, auth, key=None):
    rows = []
    for page in range(1, 21):
        data, link = get(f"{url}&per_page=100&page={page}", auth)
        value = json.loads(data)
        batch = value[key] if key else value
        require(isinstance(batch, list) and len(batch) <= 100, "Invalid page")
        rows.extend(batch)
        if 'rel="next"' not in link:
            require(not key or len(rows) == value["total_count"], "Incomplete run history")
            return rows
    raise ValueError("Pagination bound exceeded")


def inventory(rows):
    records, tags, ids = {}, {}, set()
    for row in rows:
        digest, vid = row["name"], row["id"]
        require(
            DIGEST.fullmatch(digest)
            and type(vid) is int
            and vid > 0
            and vid not in ids
            and digest not in records,
            "Duplicate or invalid identity",
        )
        ids.add(vid)
        records[digest] = row
        names = row["metadata"]["container"]["tags"]
        require(isinstance(names, list), "Invalid alias list")
        for tag in names:
            require(isinstance(tag, str) and tag and tag not in tags, "Duplicate tag")
            tags[tag] = digest
    require(records, "Empty inventory")
    return records, tags


def graph(docs):
    edges = collections.defaultdict(set)
    for digest, doc in docs.items():
        kind = doc["mediaType"]
        require(doc["schemaVersion"] == 2 and kind in INDEX | MANIFEST, "Unknown manifest")
        if kind in INDEX:
            require(doc["manifests"], "Empty index")
            for item in doc["manifests"]:
                child = item["digest"]
                require(child in docs, "Missing index child")
                edges[digest].add(child)
                subject = item.get("annotations", {}).get("vnd.docker.reference.digest")
                if subject:
                    require(subject in docs, "Missing attestation subject")
                    edges[subject].add(child)
                    edges[child].add(subject)
        else:
            for item in [doc["config"], *doc["layers"]]:
                require(DIGEST.fullmatch(item["digest"]), "Invalid descriptor")
        if "subject" in doc:
            subject = doc["subject"]["digest"]
            require(subject in docs, "Unverified orphan")
            edges[subject].add(digest)
            edges[digest].add(subject)
        for value in doc.get("annotations", {}).values():
            edges[digest].update(set(DIGEST.findall(value)) & docs.keys())
    return edges


def simulate(rows, docs, refs, runs, prs, now, *, pins=None, legacy=None, pending=()):
    """Keep double 404s on hold until the operator supplies the complete external pin set."""
    records, tags = inventory(rows)
    pins_supplied = pins is not None
    pins = set(pins or ())
    require(
        set(records) == set(docs) == set(refs) and set(pins) <= records.keys(), "Incomplete graph"
    )
    edges = graph(docs)
    keep, hold = collections.defaultdict(set), collections.defaultdict(set)
    historical = set()
    for digest in pins:
        keep[digest].add("pin")
    require(set(pending) <= records.keys(), "Unknown partial promotion")
    for digest in pending:
        hold[digest].add("partial-promotion")
    recent = []
    published = set()
    newest_pr = {}
    for tag, digest in tags.items():
        if match := PR.fullmatch(tag):
            number = int(match[1])
            if prs.get(number, {}).get("state") != "open":
                continue
            try:
                date = datetime.fromisoformat(records[digest]["created_at"])
                require(date.tzinfo is not None and date <= now, "Invalid candidate date")
                newest_pr[number] = max(date, newest_pr.get(number, date))
            except TypeError, KeyError, ValueError:
                hold[digest].add("uncertain-date")
    for run in sorted(runs, key=lambda x: x["created_at"], reverse=True):
        if run["status"] != "completed" or run["conclusion"] != "success":
            continue
        tag = "sha-" + run["head_sha"]
        if tag in tags:
            published.add(tag)
            if tags[tag] not in recent and len(recent) < 2:
                recent.append(tags[tag])
    for n, digest in enumerate(recent):
        keep[digest].add("latest-main" if n == 0 else "previous-edge")
    for tag, digest in tags.items():
        if tag in ALIASES or VERSION.fullmatch(tag):
            keep[digest].add(tag)
        elif match := PR.fullmatch(tag):
            number = int(match[1])
            pr = prs.get(number, {})
            if pr.get("state") == "open":
                current = pr.get("head", {}).get("sha", "")
                if re.fullmatch(r"[a-f0-9]{40}", current) and current.startswith(match[2]):
                    keep[digest].add("open-pr")
                elif (
                    not re.fullmatch(r"[a-f0-9]{40}", current)
                    or hold.get(digest)
                    or (datetime.fromisoformat(records[digest]["created_at"]) >= newest_pr[number])
                ):
                    hold[digest].add("changed-pr-head")
            elif pr.get("state") != "closed" or not pr.get("closed_at"):
                hold[digest].add("unknown-pr")
        elif (
            re.fullmatch(r"sha-[0-9a-f]{7}", tag)
            and re.fullmatch(r"[a-f0-9]{40}", (legacy or {}).get(tag, ""))
            and legacy[tag].startswith(tag[4:])
        ):
            # A unique run proves provenance. Operational roots still determine retention.
            historical.add(digest)
        elif tag not in published:
            hold[digest].add("unverified-publication")
    for digest, row in records.items():
        try:
            created = datetime.fromisoformat(row["created_at"])
            if created.tzinfo is None or created > now:
                raise ValueError
            if now - created <= timedelta(days=30):
                keep[digest].add("grace")
        except ValueError, TypeError, KeyError:
            hold[digest].add("uncertain-date")
        if refs[digest] == "api-and-fallback-unavailable" and pins_supplied:
            # Complete inventory and graph were checked above. The closure pass
            # still protects descendants of retained and unresolved roots.
            continue
        if refs[digest] not in ("api-empty", "fallback-empty"):
            hold[digest].add("referrers")
            if refs[digest] == "api-and-fallback-unavailable":
                hold[digest].add("referrers-double-404")
    # Distinguish dependencies of proven roots from those of unresolved ones.
    for roots, reason in ((keep, "retained-parent"), (hold, "unresolved-parent")):
        queue = list(roots)
        seen = set(queue)
        while queue:
            parent = queue.pop()
            for child in edges[parent]:
                roots[child].add(reason)
                if child not in seen:
                    queue.append(child)
                    seen.add(child)
    return {
        d: {
            "id": records[d]["id"],
            "status": "PROTECTED" if d in keep else "HOLD" if d in hold else "REVIEW",
            "reasons": sorted(
                keep[d]
                | hold[d]
                | ({"verified-historical-publication"} if d in historical else set())
            ),
        }
        for d in records
    }


def registry_snapshot(records, tags, token):
    auth = "Bearer " + token

    def inspect(digest):
        raw, _ = get(f"{REGISTRY}/manifests/{digest}", auth)
        require("sha256:" + hashlib.sha256(raw).hexdigest() == digest, "Digest mismatch")
        index, link = get(f"{REGISTRY}/referrers/{digest}", auth, missing=True)
        prefix = digest.replace(":", "-")
        fallback = index is None
        if fallback:
            index, link = get(f"{REGISTRY}/manifests/{prefix}", auth, missing=True)
        state = "unverified"
        if index is None:
            state = "api-and-fallback-unavailable"
        if index and not link and not any(t == prefix or t.startswith(prefix + ".") for t in tags):
            doc = json.loads(index)
            if (
                doc.get("schemaVersion") == 2
                and doc.get("mediaType") in INDEX
                and doc.get("manifests") == []
            ):
                state = "fallback-empty" if fallback else "api-empty"
        return digest, json.loads(raw), state

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(inspect, records))
    return {d: doc for d, doc, _ in results}, {d: ref for d, _, ref in results}


def interrupted_references(histories, tags):
    """Keep the possible publication targets of each failed run within its own channel."""
    pending = set()
    for channel, runs in histories.items():
        successful = {}
        if channel in ("edge", "beta"):
            for run in runs:
                if run["conclusion"] == "success" and run.get("created_at"):
                    revision = run["head_sha"]
                    successful[revision] = max(successful.get(revision, ""), run["created_at"])
        for run in runs:
            if run["conclusion"] == "success":
                continue
            revision = run["head_sha"]
            if run.get("created_at") and successful.get(revision, "") > run["created_at"]:
                continue
            if channel == "edge":
                tag = "sha-" + revision
                if tag in tags:
                    pending.add(tags[tag])
            elif channel == "beta":
                pending.update(
                    digest
                    for tag, digest in tags.items()
                    if tag.startswith("beta-")
                    and tag.endswith("-" + revision)
                    and VERSION.fullmatch(tag)
                )
            elif channel == "stable":
                # The dispatch SHA is the policy revision, not the version input.
                # A run listing cannot distinguish versioned Stable targets.
                pending.update(
                    digest
                    for tag, digest in tags.items()
                    if tag.startswith("v") and VERSION.fullmatch(tag)
                )
    return pending


def publication_history(auth, tags):
    """Observe the three current publisher histories, without assuming writer exclusion."""
    histories = {}
    for channel in ("edge", "beta", "stable"):
        path = f"publish-{channel}-amd64.yml"
        runs = pages(API + f"/actions/workflows/{path}/runs?branch=main", auth, "workflow_runs")
        for run in runs:
            require(
                run["path"] == f".github/workflows/{path}"
                and run["head_branch"] == "main"
                and re.fullmatch(r"[a-f0-9]{40}", run["head_sha"]),
                "Unexpected publication history",
            )
            require(run["status"] == "completed", "Publication still active")
        histories[channel] = runs
    return histories, interrupted_references(histories, tags)


def pull_requests(auth, tags):
    prs = {}
    for number in sorted({int(m[1]) for tag in tags if (m := PR.fullmatch(tag))}):
        raw, _ = get(f"{API}/pulls/{number}", auth)
        pr = json.loads(raw)
        require(pr["number"] == number, "Unexpected PR")
        prs[number] = {
            "state": pr["state"],
            "closed_at": pr.get("closed_at"),
            "head": {"sha": pr.get("head", {}).get("sha", "")},
        }
    return prs


def main():
    require(
        os.environ["GITHUB_REPOSITORY"] == OWNER + "/" + REPO
        and os.environ["GITHUB_REF"] == "refs/heads/main"
        and os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch"
        and os.environ["GITHUB_ACTOR_ID"] == "16572400"
        and os.environ["GITHUB_TRIGGERING_ACTOR"] == OWNER
        and os.environ["GITHUB_RUN_ATTEMPT"] == "1",
        "Expected first owner dispatch",
    )
    token = os.environ["GITHUB_TOKEN"]
    auth = "Bearer " + token
    expected = os.environ["GITHUB_SHA"]
    require(re.fullmatch(r"[a-f0-9]{40}", expected), "Expected revision")
    require(json.loads(get(API + "/commits/main", auth)[0])["sha"] == expected, "Main changed")
    rows = pages(VERSIONS + "?state=active", auth)
    records, tags = inventory(rows)
    histories, pending = publication_history(auth, tags)
    basic = base64.b64encode(f"{OWNER}:{token}".encode()).decode()
    query = urllib.parse.urlencode({"service": "ghcr.io", "scope": f"repository:{IMAGE}:pull"})
    raw, _ = get("https://ghcr.io/token?" + query, "Basic " + basic)
    docs, refs = registry_snapshot(records, tags, json.loads(raw)["token"])
    runs = histories["edge"]
    historical = pages(
        API + "/actions/workflows/container.yml/runs?event=push&status=success",
        auth,
        "workflow_runs",
    )
    legacy = {}
    for tag in tags:
        if not re.fullmatch(r"sha-[0-9a-f]{7}", tag):
            continue
        matches = [
            r["head_sha"]
            for r in historical
            if r["head_sha"].startswith(tag[4:])
            and r["event"] == "push"
            and r["path"] == ".github/workflows/container.yml"
            and r["conclusion"] == "success"
        ]
        if len(matches) == 1:
            legacy[tag] = matches[0]
    prs = pull_requests(auth, tags)
    require(inventory(pages(VERSIONS + "?state=active", auth))[0] == records, "Inventory changed")
    require(publication_history(auth, tags) == (histories, pending), "Publication history changed")
    require(pull_requests(auth, tags) == prs, "PR state changed")
    require(json.loads(get(API + "/commits/main", auth)[0])["sha"] == expected, "Main changed")
    now = datetime.now(UTC)
    result = simulate(rows, docs, refs, runs, prs, now, legacy=legacy, pending=pending)
    # A local observation cannot establish an external pin or a deployed rollback.
    for row in result.values():
        if row["status"] == "REVIEW":
            row["status"] = "HOLD"
            row["reasons"].append("external-references-not-confirmed")
    print("30 days", collections.Counter(row["status"] for row in result.values()))
    print(json.dumps({"revision": expected, "observed_utc": now.isoformat(), "rows": result}))


if __name__ == "__main__":
    try:
        main()
    except ValueError, KeyError, TypeError, OSError, AttributeError:
        raise SystemExit("GHCR preview stopped: invalid, incomplete or changed evidence") from None
