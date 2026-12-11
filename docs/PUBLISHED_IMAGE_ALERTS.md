# Published-image vulnerability alerts (#673)

The existing weekly Edge AMD64 rescan resolves the published tag to a digest and scans the exact image. The report, image identity, scanner and database metadata are kept for seven days. The read-only audit validates coverage and completes evidence upload before releasing bounded counts to the separate reconciliation job.

Only scheduled/manual runs on main may write issues. PR runs remain read-only and baseline-only. Main runs share one concurrency group; a failed/partial scan cannot close an issue. The existing fixable-critical gate still fails main scans with actionable findings.

The automation uses one fixed issue title, `[security] published image vulnerability alert`, and an exact marker plus GitHub Actions bot ownership. It creates, updates, reopens or closes that same issue. Ambiguous duplicates or human-owned matches cause failure instead of mutation. High and unfixed critical findings are visible in the evidence but do not open a new issue. The body contains bounded counts, exact digest and run link, not raw diagnostic data. No package writes or persistent caches.

The fixture test exercises creation, update, reopen, close, no-op, human ownership, duplicates and invalid counts/digest without contacting GitHub. Live notification acceptance requires an authorized main scheduled/manual execution after merge. Do not generate real vulnerabilities or publish images to exercise it. Stable and dev are not added as recurring supported channels until their publication/support status is verified. Individual high CVEs and development/build dependency coverage remain in #673.
