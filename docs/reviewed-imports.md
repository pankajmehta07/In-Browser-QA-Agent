# Reviewed definition imports

The FastAPI Test Library supports separately enabled reviewed imports with
`ENABLE_REVIEWED_IMPORTS=true`, the operator gate and background-job database
configuration. Apply migration `0015_reviewed_imports.sql` through reviewed
migration tooling. No export, source database, workbook, or historical record is
read automatically. The earlier offline import-preview CLI remains read-only.

Upload either an authorized format-version-one legacy JSON export or a text-only
XLSX with exactly one `Tests` sheet and `Name`, `Instructions` columns. The limit
is 2 MiB per upload, 1000 candidates and 100 selected definitions per application.
Workbook expansion is bounded; formulas, external relationships and recognized
macro content are refused. Workbook definitions have no executable plan until a
separate reviewed plan is created. Deterministic workbook row IDs support retries.

Legacy definitions reuse the existing conservative mapping/validation. Unsupported
records, incomplete history, foreign source teams and conflicting definitions are
not candidates. Runs, approvals, queues, sessions, cookies, artifact paths and
selector-healing authority are never imported. No import executes a test or uses
a provider. Only selected supported definitions are applied.

The preview is digest-bound, scoped, expires after 15 minutes and must be reviewed
before confirmation. There are at most 20 live previews per operator namespace;
expired preview payloads are removed when staging another preview. Selected
definitions/history can contain sensitive text: this is not a sanitization tool.
Do not upload secrets or data without authority to retain it.

Source UUIDs are preserved. Existing destination IDs and deleted native history
reserve their IDs and cause an atomic conflict; there is no overwrite, renumbering
or partial selection commit. A source-digest/ID ledger makes retries idempotent,
even after the active destination definition is deleted. Imported native
definitions start at revision 1. Valid source revision history is preserved
verbatim in `reviewed_import_items.source_history`, with original source revision
metadata, not replayed through native revision triggers or rewritten to look like
native edit history. Review and export this archive through authorized database
tooling; it is not merged into the native revision editor.

This intentionally does not perform arbitrary workbook interpretation, restore
an entire prototype database or import all historical run/approval formats. No
real source data was imported as part of implementation; verification uses
synthetic exports and disposable PostgreSQL only.
