"""Private one-off maintenance for News #357. No scheduled execution."""

import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

if __package__:
    from . import ghcr_preview as p
else:
    import ghcr_preview as p

REF = "maintenance/ghcr-news-20261228"
PUBLISHERS = {348245628: "edge", 410614557: "beta", 348224486: "stable"}
READ_ONLY = {
    47900772715: (
        345197660,
        ".github/workflows/container.yml",
        "pull_request",
        "chore/738-debian-source-inventory",
        "2026-12-07T19:29:29Z",
    ),
    47900628332: (
        431441799,
        "dynamic/github-code-scanning/codeql",
        "dynamic",
        "refs/pull/739/head",
        "2026-12-07T19:27:42Z",
    ),
}
READ_ONLY_HEAD = "775339f834d1cdc6bc51b7602b87443acda9e691"
AUTH = "Bearer " + os.environ.get("GITHUB_TOKEN", "")


def read(path):
    url = "https://api.github.com/rate_limit" if path == "/rate_limit" else p.API + path
    return json.loads(p.get(url, AUTH)[0])


def check_read_only_run(run):
    """Two verified News checks. Neither can publish packages or dispatch publishers."""
    number = run["id"]
    p.require(number in READ_ONLY, "Unexpected active run")
    wid, path, event, branch, when = READ_ONLY[number]
    p.require(
        run["workflow_id"] == wid
        and run["path"] == path
        and run["event"] == event
        and run["head_branch"] == branch
        and run["head_sha"] == READ_ONLY_HEAD
        and run["repository"]["id"] == run["head_repository"]["id"] == 1348500883
        and run["actor"]["id"] == run["triggering_actor"]["id"] == 16572400
        and run["status"] == "queued"
        and run["run_attempt"] == 1
        and run["conclusion"] is None
        and run["created_at"] == run["updated_at"] == when,
        "Queued check changed",
    )
    jobs = read(f"/actions/runs/{number}/jobs")
    p.require(jobs["total_count"] == 0 and jobs["jobs"] == [], "Queued check has jobs")


def guard(head, main, *, writing):
    p.require(datetime.now(UTC) < datetime(2026, 12, 30, 8, tzinfo=UTC), "Maintenance expired")
    p.require(
        read("/commits/main")["sha"] == main
        and read("/git/ref/heads/" + REF)["object"]["sha"] == head,
        "Revision changed",
    )
    if writing:
        data = read("/actions/workflows?per_page=100")
        p.require(len(data["workflows"]) == data["total_count"], "Incomplete workflow inventory")
        for key, channel in PUBLISHERS.items():
            items = [w for w in data["workflows"] if w["id"] == key]
            p.require(
                len(items) == 1
                and items[0]["state"] == "disabled_manually"
                and items[0]["path"] == f".github/workflows/publish-{channel}-amd64.yml",
                "Publisher not paused",
            )
    for state in ("queued", "in_progress", "requested", "waiting", "pending"):
        runs = p.pages(p.API + "/actions/runs?status=" + state, AUTH, "workflow_runs")
        for run in runs:
            if run["id"] == int(os.environ["GITHUB_RUN_ID"]):
                continue
            p.require(state == "queued", "Another run is active")
            check_read_only_run(run)


def select(records, docs, rows):
    keep = {d for d, r in rows.items() if r["status"] == "PROTECTED"}
    candidates = {d for d, r in rows.items() if r["status"] == "REVIEW"}
    p.require(set(rows) == set(records) == set(docs) == keep | candidates, "Unresolved inventory")
    p.require((len(keep), len(candidates)) == (10, 217), "Changed approved scope")
    edges = p.graph(docs)
    p.require(all(edges[d] <= keep for d in keep), "Missing retained dependency")
    # Bidirectional subject edges protect the closure. For retirement, the
    # parent or subject must precede its dependent descriptor.
    incoming = {d: set() for d in candidates}
    for d, doc in docs.items():
        children = {item["digest"] for item in doc.get("manifests", [])}
        for item in doc.get("manifests", []):
            subject = item.get("annotations", {}).get("vnd.docker.reference.digest")
            if subject and item["digest"] in candidates:
                incoming[item["digest"]].add(subject)
        if "subject" in doc and d in candidates:
            incoming[d].add(doc["subject"]["digest"])
        for child in children & candidates:
            incoming[child].add(d)
    ordered, seen = [], set()
    while len(seen) < len(candidates):
        ready = sorted(
            (d for d in candidates - seen if incoming[d] <= seen), key=lambda d: records[d]["id"]
        )
        p.require(ready, "Unresolved dependencies")
        ordered.extend(ready)
        seen.update(ready)
    return keep, ordered


def manifest(row):
    return (
        row["id"],
        row["name"],
        sorted(row["metadata"]["container"]["tags"]),
        row["created_at"],
        row["updated_at"],
    )


def verify_preview(head, digest):
    run_id = os.environ["PREVIEW_RUN"]
    p.require(run_id.isdigit() and run_id != os.environ["GITHUB_RUN_ID"], "Invalid preview ID")
    run = read("/actions/runs/" + run_id)
    p.require(
        run["id"] == int(run_id)
        and run["head_sha"] == head
        and run["head_branch"] == REF
        and run["event"] == "workflow_dispatch"
        and run["run_attempt"] == 1
        and run["actor"]["id"] == run["triggering_actor"]["id"] == 16572400
        and run["conclusion"] == "success"
        and run["workflow_id"] == 343790686
        and run["path"] == ".github/workflows/ci.yml",
        "Invalid preview",
    )
    jobs = read("/actions/runs/" + run_id + "/jobs")["jobs"]
    p.require(
        {j["name"]: j["conclusion"] for j in jobs}
        == {"preview": "success", "apply": "skipped", "test": "success"},
        "Expected successful independent preview",
    )
    artifacts = [
        a
        for a in read("/actions/runs/" + run_id + "/artifacts")["artifacts"]
        if a["name"].startswith("news-plan-")
    ]
    p.require(
        len(artifacts) == 1
        and not artifacts[0]["expired"]
        and artifacts[0]["name"] == "news-plan-" + digest,
        "Preview hash mismatch",
    )


def retire(head, main, records, keep, order, token):
    expected = {d: manifest(row) for d, row in records.items()}
    auth = "Bearer " + token

    def reconcile():
        current, _ = p.inventory(p.pages(p.VERSIONS + "?state=active", AUTH))
        p.require({d: manifest(row) for d, row in current.items()} == expected, "Inventory changed")

    def verify_survivors():
        for d in sorted(keep):
            raw, _ = p.get(p.REGISTRY + "/manifests/" + d, auth)
            p.require("sha256:" + hashlib.sha256(raw).hexdigest() == d, "Survivor unavailable")

    reconcile()
    verify_survivors()
    for pos, d in enumerate(order, 1):
        quota = read("/rate_limit")["resources"]["core"]
        while quota["remaining"] < 100:
            delay = max(1, quota["reset"] - int(time.time()) + 2)
            p.require(0 < delay <= 3700 and quota["limit"] >= 100, "Invalid request budget")
            time.sleep(delay)
            quota = read("/rate_limit")["resources"]["core"]
        vid = records[d]["id"]
        url = p.VERSIONS + "/" + str(vid)
        p.require(manifest(json.loads(p.get(url, AUTH)[0])) == expected[d], "Identity changed")
        tags = records[d]["metadata"]["container"]["tags"]
        for pr in p.pull_requests(AUTH, tags).values():
            p.require(pr["state"] == "closed" and pr["closed_at"], "PR reopened")
        # No retry of an uncertain deletion. Use only the package endpoint for
        # the bound version, with the job token and a fresh referrer check.
        _, refs = p.registry_snapshot([d], tags, token)
        p.require(
            refs[d] in ("api-empty", "fallback-empty", "api-and-fallback-unavailable"),
            "Referrers changed",
        )
        guard(head, main, writing=True)
        response = subprocess.run(
            [
                "gh",
                "api",
                "--method",
                "DELETE",
                "--include",
                url.removeprefix("https://api.github.com/"),
            ],
            capture_output=True,
            timeout=60,
            check=True,
        )
        p.require(response.stdout.splitlines()[0].split()[1] == b"204", "Deletion not confirmed")
        print("HTTP 204", vid, flush=True)
        for delay in (0, 2, 5, 10):
            if delay:
                time.sleep(delay)
            if (
                p.get(url, AUTH, missing=True)[0] is None
                and p.get(p.REGISTRY + "/manifests/" + d, auth, missing=True)[0] is None
            ):
                break
        else:
            raise ValueError("Deletion still visible")
        del expected[d]
        print("Verified absent", vid, flush=True)
        verify_survivors()
        if pos % 10 == 0:
            reconcile()
    reconcile()
    guard(head, main, writing=True)


def main():
    writing = os.environ["MODE"] == "apply"
    p.require(os.environ["MODE"] in {"preview", "apply"}, "Invalid mode")
    p.require(
        os.environ["GITHUB_WORKFLOW_REF"]
        == f"{p.OWNER}/{p.REPO}/.github/workflows/ci.yml@refs/heads/{REF}",
        "Wrong workflow",
    )
    head = os.environ["GITHUB_SHA"]
    historical = read("/contents/.github/workflows/container.yml?ref=" + READ_ONLY_HEAD)
    p.require(
        historical["sha"] == "3c511b0a584949d4ab7366b01547eaaf089ab6c3",
        "Unexpected historical CI definition",
    )
    main_sha, records, _, docs, refs, rows, token = p.main(maintenance=True)
    guard(head, main_sha, writing=writing)
    keep, order = select(records, docs, rows)
    plan = {
        "repository": p.REPO,
        "decision": 8157888013,
        "main": main_sha,
        "head": head,
        "protected": [manifest(records[d]) for d in sorted(keep)],
        "candidates": [manifest(records[d]) for d in order],
        "referrers": refs,
    }
    # Resume only the exact survivors of the interrupted operation. The
    # receipt for run 52377405147 confirms the first 96 absent.
    remaining = dict(plan)
    remaining.pop("head")
    scope = hashlib.sha256(json.dumps(remaining, sort_keys=True, separators=(",", ":")).encode())
    p.require(
        scope.hexdigest() == "69289baf214c0248f215fac8664ef94ecb94e5ea8fccd298a3e3044d7d7f227d",
        "Unexpected residual scope",
    )
    raw = json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()
    digest = hashlib.sha256(raw).hexdigest()
    if not writing:
        Path("news-plan.json").write_bytes(raw)
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print("digest=" + digest, file=out)
        print("Read-only preview", digest, len(order), len(keep))
        return
    p.require(os.environ["APPROVED_PLAN"] == digest, "Plan changed")
    verify_preview(head, digest)
    retire(head, main_sha, records, keep, order, token)


if __name__ == "__main__":
    try:
        main()
    except ValueError as exc:
        sys.exit(f"Maintenance stopped: {exc}")
    except KeyError, TypeError, OSError, subprocess.SubprocessError:
        sys.exit("Maintenance stopped. Reconcile all receipts before any new operation.")
