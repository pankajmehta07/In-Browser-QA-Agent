# Version-two browser actions

This PR depends on the test-configuration storage PR. It adds a control-aware
engine to `python-services/`; it does not replace the existing native runner,
parser, healing resolver, CLI, or audit routes, or switch the dashboard backend.

## Versioned behavior

Existing `schema_version: 1` plans retain their original five actions and their
original execution path. In particular, `goto` asserts a heading; it has never
meant an arbitrary URL navigation. Version 1 still rejects the new control
actions. Existing historical snapshots are not rewritten.

Reviewed version-two plans use the following additional actions:

| Actions | Behavior |
| --- | --- |
| `navigate` | Open an absolute HTTP(S) URL within the configured origin. |
| `check_url`, `check_page_title` | Assert a literal substring in URL/title; `value` required, target optional. |
| `type`, `clear` | Fill/clear editable inputs, dates, textareas, or contenteditable controls. Never fill dropdowns/sliders. |
| `select` | Choose one enabled native option by its exact label or value. Invalid choices list available options. |
| `set_range` | Set a native range slider within its min/max/step bounds and dispatch input/change events. |
| `check`, `uncheck` | Set a native checkbox/radio state using Playwright. |
| `click`, `double_click`, `hover`, `press` | Operate on a uniquely observed accessible control. `press` requires a key value. |
| `press_escape` | Press Escape in the current page; target not required. |
| `confirm_click` | Click and accept exactly one native confirmation with the exact reviewed message in `value`. |
| `check_visible`, `check_hidden`, `wait_for` | Check visible/hidden state, or wait for visibility. Absence satisfies hidden. |
| `check_text`, `check_contains`, `check_value` | Exact text, contained text/value, or exact native input/textarea/select value. |
| `check_enabled`, `check_disabled` | Assert enabled/disabled state without attempting a write. |
| `check_checked`, `check_unchecked` | Assert native checkbox/radio state. |
| `check_valid`, `check_invalid` | Assert native HTML validity, not an invented business rule. |
| `goto` | Still assert an exact heading; use `navigate` for a URL or `click` for an observed tab. |

The version-two engine prioritizes an active dialog, then exact labels,
accessible roles/names, and exact text. Ambiguity fails instead of choosing an
arbitrary `.first` match. Nested dropdown labels also resolve by their native
combobox accessible name. Unavailable controls, disabled/read-only fields,
invalid options, and slider constraint failures produce actionable errors.

Ordinary clicks never approve a native confirmation. Unexpected native dialogs
are dismissed and the step fails. `confirm_click` dismisses mismatched dialogs;
it does not infer permission or replace Page Agent record/action approval. A
click can have effects before a dialog appears, so failures must not be blindly
retried. HTML confirmation modals require ordinary explicit, reviewed steps.

## Example

```json
{
  "schema_version": 2,
  "setup": [{"action": "click", "target": "Add Task"}],
  "steps": [
    {"action": "type", "target": "Task Name", "value": "Review API"},
    {"action": "select", "target": "Assignee", "value": "Alice Johnson"},
    {"action": "type", "target": "Due date", "value": "2026-11-13"},
    {"action": "click", "target": "Add Task"},
    {"action": "check_visible", "target": "Review API"}
  ],
  "cleanup": []
}
```

Targets are accessible names, not CSS selectors. Custom widget interaction is
not guessed; unsupported dropdown/slider implementations need an explicit
control contract in the discovery/planning work. Version-two exact resolution
does not silently apply the existing global healing memory to a different site.
Version-one healing continues unchanged; origin-scoped healing is later work.

## Rollout and checks

Apply migration `0004_control_plan_version.sql` explicitly through the existing
migration command. It accepts versions 1/2 in the plan column without changing
revision history; `/compat/health` requires migration 4. Saved-plan execution
remains opt-in and requires the existing revision pin and explicit consent.
PR 6 upgrades instruction preview to review-only version-two drafts. The native
instruction helper retains its version-one contract; see
[workflow preview](dashboard-instruction-preview.md).

Requested navigation is checked against the configured origin before opening;
the resulting URL is checked afterward and between steps. This is not a network
sandbox: redirects/subresource requests need the later target-policy layer.

Run the normal Python suite, the opt-in PostgreSQL migration suite, and the
local Chromium control tests. CI runs the new control fixture suite with no
external write probes or live provider calls. Tests cover version-one behavior,
dropdown choices, dates, ranges/events, checkbox state, validity, modal scoping,
ambiguous/disabled/read-only controls, confirmations, and explicit navigation.
