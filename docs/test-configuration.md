# Test configuration and provenance

This is the storage foundation for the feature-parity migration (PR 1). It adds
configuration to the shared typed PostgreSQL `tests` table; it does not introduce
the prototype's generic record store or switch the dashboard away from Express.

## API contract

Native `/tests` and dashboard `/compat/tests` create/update requests accept an
optional `configuration` object. Both interfaces deliberately use the same
snake_case keys inside that object:

```json
{
  "configuration": {
    "target_url": "http://127.0.0.1:5173/",
    "use_saved_session": true,
    "category": "Projects",
    "requirement_id": "QA-124",
    "expected_outcome": "The named project appears in the list.",
    "variables": {"project_name": "Rudra"},
    "generation_metadata": {"provider": "groq", "status": "ready"},
    "source_metadata": {"page_agent_id": "conversation-1", "case_id": "create-project"}
  }
}
```

- Configuration is returned on test detail/list responses. New definitions saved
  through the store include explicit defaults. Existing definitions receive `{}`
  during migration, meaning no override. Historical snapshots remain unchanged.
- Defaults are no target, session reuse off, category `Manual`, no requirement or
  expected outcome, and empty variables/generation/source dictionaries.
- Omitting configuration on update preserves it. Supplying configuration patches
  its top-level keys; dictionaries such as `variables` are replaced as a whole.
  Send `{ "variables": {} }` to clear variables, or `target_url: null` to clear
  the target. The configuration object itself cannot be null.
- Unknown configuration keys, non-HTTP(S) URLs, embedded URL credentials, and
  invalid field types are rejected. Local HTTP origins are valid for demo tests.
  This is URL syntax validation, not authorization or an SSRF protection boundary.
- Variables must contain strings. Variable and metadata dictionaries are limited
  to 100 keys and 32 KiB of ASCII-escaped JSON each. Metadata is bounded JSON,
  not arbitrary executable data. Do not put passwords, tokens, session storage,
  or other secrets in these fields: they appear in revision snapshots/API reads.
- Native updates retain their optional `expected_revision` contract; compatibility
  updates still require `expectedRevision`. A changed configuration increments
  the revision atomically and is included in its immutable snapshot. Stale writes
  fail; equivalent/no-op edits do not create extra revisions.
- Setup/test/optional cleanup remain in the existing versioned `plan`, not in a
  second conflicting collection of configuration steps.

## Execution boundary

These settings are persisted, not yet interpreted by the shared runner. In
particular, storing a target URL does not authorize or change the execution
origin, session reuse is not implemented by this PR, and variable substitution
is deferred to the lifecycle PR. Existing configured-target checks, action
versions, explicit execution consent, and opt-in flags remain unchanged.

## Migration and verification

Apply `0003_test_configuration.sql` through the existing explicit migration
command after backup/rehearsal, as described in [database migrations](database-migrations.md).
Do not edit migration 0001/0002, replace the database, or run migrations on API
startup. `/compat/health` now requires migration 3.

The migration adds a non-null JSON-object column and extends revision change
detection. It does not rewrite previous snapshots, reset IDs/revisions, delete
tests/runs, or fabricate historical configuration values.

From `python-services/`, using the Fuse worktree's virtual environment:

```powershell
..\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
```

The existing opt-in PostgreSQL suite additionally verifies fresh installs,
upgrades from version 2, partial updates, no-op and stale edits, retained history
after deletion, and invalid direct SQL shapes. It creates/drops unique disposable
databases using `MIGRATION_TEST_ADMIN_DSN`; never point it at an application
database or commit the DSN. Browser tests use local fixtures and mocked LLMs.
