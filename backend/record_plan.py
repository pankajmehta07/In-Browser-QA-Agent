"""Track record names introduced by observed create/edit forms in step order."""

import re


def record_action_matches(target, record_names, controls):
    return any(control.get("record") and target.casefold() == control["name"].replace(control["record"], name).casefold()
               for control in controls for name in record_names)


def record_provenance(groups, controls):
    created, drafts, renamed, pending, before = set(), set(), set(), {}, {}
    introductions = []
    editing = False
    for group in ("setupSteps", "steps", "cleanupSteps"):
        for index, step in enumerate(groups.get(group, [])):
            before[group, index] = (set(created), set(drafts))
            action, target = step["action"], step.get("target", "")
            matching = [control for control in controls if control.get("name", "").casefold() == target.casefold()]
            if action == "click" and re.match(r"^edit\b", target, re.I) and record_action_matches(target, created, controls):
                editing = True
            if action in ("type", "clear"):
                fields = [control for control in matching if re.search(r"\b(name|title)\b", control["name"], re.I)
                          and control.get("role") in (None, "textbox") and control.get("type") in (None, "", "text")]
                for field in fields:
                    dialog = field.get("dialog", "")
                    if bool(re.search(r"\bedit\b", dialog, re.I)) != editing:
                        continue
                    value = step.get("value", "") if action == "type" else ""
                    pending[dialog] = value
                    if value:
                        drafts.add(value)
            if action not in ("click", "confirm_click"):
                continue
            for dialog, value in list(pending.items()):
                submit = any(control.get("type") == "submit" and control.get("dialog", "") == dialog for control in matching)
                legacy_submit = not dialog and any(not control.get("role") for control in matching) and re.match(r"^(create|add|new)\b", target, re.I)
                if value and (submit or legacy_submit):
                    if value not in created:
                        introductions.append({"phase": "setup" if group == "setupSteps" else "cleanup" if group == "cleanupSteps" else "test", "index": index, "name": value})
                    created.add(value)
                    if editing:
                        renamed.add(value)
                    pending.clear()
                    editing = False
                    break
            if target.casefold() in ("cancel", "close"):
                pending.clear()
                editing = False
            if action == "click" and re.match(r"^(create|add|new)\b", target, re.I) and not pending:
                editing = False
    return {"created": created, "drafts": drafts, "renamed": renamed, "before": before, "introductions": introductions}
