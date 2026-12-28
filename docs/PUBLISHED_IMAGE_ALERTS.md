# Published-image vulnerability alerts (#673)

The existing weekly AMD64 rescan resolves Edge, Stable and the supported immutable Beta tag to exact digests. Each channel keeps its own seven-day evidence with scanner and database metadata and the CISA KEV snapshot. Update the Beta reference when support changes.

PR runs are read-only. Only scheduled or manual runs on main can reconcile alerts. The writer downloads the current attempt's artifact and validates the image, report and catalog before looking up an issue. A failed or partial scan cannot close an alert. Re-run all jobs to refresh the entire attempt.

Each channel has one bot-owned issue. The Edge issue retains its original title. Its fingerprint includes the digest, finding identities, severity, patch versions and KEV membership. New or changed HIGH and CRITICAL findings prompt an owner mention. An unchanged open alert needs no update. A complete clean scan closes the matching alert. Ambiguous or human-owned issues stop reconciliation.

The fixture exercises creation, update, reopening, closure, no-op, ownership, pagination and invalid evidence without writing to GitHub. Verify actual notification delivery with the owner on an authorized main run. The issue records a digest and evidence link. CI success leaves the publication gate independent.
