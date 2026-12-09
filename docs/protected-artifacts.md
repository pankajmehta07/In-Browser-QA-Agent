# Private execution evidence

Opt-in native saved-plan runs can record a Playwright trace and final viewport
PNG with `ENABLE_RUN_ARTIFACTS=true` and an existing private `RUN_ARTIFACT_ROOT`.
The operator gate also activates when this flag alone is enabled. Nothing is
captured by default; no screenshots or trace contents are sent to a model.

Run History offers downloads and an explicitly selected reference/current-run
comparison. Comparisons require the same test ID, definition revision, exact
target URL, and image dimensions. They report changed pixels, not pass/fail,
business requirements or confirmed bugs. No baseline is silently created or
updated, and published definitions remain unchanged. This is an on-demand
comparison, not an automatic visual-baseline promotion service.

Artifacts have private random filenames and capture-time SHA-256/size metadata.
Downloads accept run IDs only, resolve only persisted run references under the
configured root, verify digests, and return no-store/nosniff responses. Dashboard
DTOs expose availability, not server paths. Trace downloads are attachments; do
not automatically upload them to a public trace viewer. The existing failure
screenshot route remains compatible.

Traces contain DOM snapshots, screenshots, network data and possibly credentials
or personal information. Enable them only with authorization, restrict filesystem
ACLs (including on Windows), use encrypted storage where required, and enforce
filesystem quotas and a retention policy. Capture failures do not change the
test verdict. Interrupted captures can leave unreferenced private files requiring
operator retention cleanup. Reads are capped at 20 MiB; image decoding is capped
at eight million pixels. Recording disk usage requires a filesystem quota; the
post-capture read limit is not a streaming recorder quota.

Capture is for the native saved-plan executor, including its scheduled runs;
Page Agent adaptive journals remain their existing separate evidence mechanism.
No historic artifact paths are imported or granted authority by this feature.
