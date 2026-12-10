import hashlib
import re
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import async_playwright

from backend.target_policy import protect_context
from backend.login_design import login_form


ARTIFACTS = Path(__file__).resolve().parent.parent / "server" / "data" / "screenshots"
WRITE_WORDS = re.compile(r"\b(delete|remove|edit|update|save|submit|confirm|archive|publish|send|invite|pay|purchase|checkout|upload|transfer|logout|log out|sign out)\b", re.I)


def classify_control(control):
    if control.get("role") not in ("button", "link"):
        return "field"
    if control.get("type") == "submit" or WRITE_WORDS.search(control.get("name") or ""):
        if control.get("type") != "submit" and re.match(r"^edit\b", control.get("name", ""), re.I):
            return "inspect"
        return "write"
    return "safe"


def select_target(controls, goal):
    words = re.findall(r"[a-z0-9]+", goal.casefold())
    words = [word.removesuffix("s") for word in words]
    matches = []
    for control in controls:
        if not control.get("navigation") or control.get("role") not in ("button", "link", "tab"):
            continue
        name = [word.removesuffix("s") for word in re.findall(r"[a-z0-9]+", control["name"].casefold())]
        if name and any(words[index:index + len(name)] == name for index in range(len(words))):
            matches.append((len(name), control))
    if not matches:
        return None
    matches.sort(key=lambda item: item[0], reverse=True)
    return matches[0][1] if len(matches) == 1 or matches[0][0] > matches[1][0] else None


def page_features(controls):
    names = [item["name"] for item in controls]
    features = [{"id": "overview", "label": "Page and navigation", "controlNames": names[:30],
                 "scenarios": "Page opens, list content, visible controls, record details and related navigation."}]
    if login_form(controls):
        features.append({"id": "login", "label": "Authentication", "scenarios": "Tester-confirmed valid and invalid credentials, empty fields, and observed native constraints."})
    for key, label, pattern, scenarios in [
        ("create", "Record creation", r"^(create|add|new)\b", "Successful creation with disposable data and observed valid values. Discard coverage is meaningful only with unsaved changes and verification that no record was created."),
        ("edit", "Record updates", r"^edit\b", "Create a disposable record in setup; update fields, save, and verify the persisted changes."),
        ("delete", "Delete", r"^(delete|remove)\b", "Create a disposable record, delete exactly that fixture, verify removal and unaffected list. Do not delete existing records."),
    ]:
        relevant = [name for name in names if re.search(pattern, name, re.I)]
        if relevant:
            features.append({"id": key, "label": label, "controlNames": relevant[:8], "scenarios": scenarios})
    filters = [item["name"] for item in controls if not item.get("dialog") and (
        item["role"] == "combobox" or "search" in item["name"].casefold())]
    if filters:
        features.append({"id": "filters", "label": "Search and filters", "controlNames": filters,
                         "scenarios": "Each observed filter option, matching and nonmatching searches, clearing/resetting, combined filters. Set up disposable data when needed."})
    state_controls = [item["name"] for item in controls if item.get("role") == "checkbox" and item.get("record") and not item.get("dialog")]
    if state_controls:
        features.append({"id": "state", "label": "Record state changes", "controlNames": state_controls,
                         "scenarios": "Change and verify an observed checkbox state on an independently created disposable record."})
    fields = [item for item in controls if item["role"] in ("textbox", "combobox", "slider", "checkbox", "spinbutton") and item.get("dialog")]
    if fields:
        features.append({"id": "validation", "label": "Validation and boundaries", "controlNames": [item["name"] for item in fields],
                         "scenarios": "Observed required/HTML constraints using check_invalid/check_valid, empty fields, whitespace, long and Unicode input, each select option, slider min/max and disabled states. Unknown business rules need input; do not invent limits."})
    return features


def _priority(control, goal):
    words = {word.casefold().rstrip("s") for word in re.findall(r"[A-Za-z]{4,}", goal)}
    words -= {"test", "page", "workflow", "feature", "case", "edge", "website"}
    name = control["name"].casefold()
    return sum(word in name for word in words) * 10 + ("create" in name) * 3


INVENTORY_JS = r"""() => {
  const selectors = 'a[href],button,input:not([type=hidden]),select,textarea,[role=button],[role=tab],[role=combobox],[role=checkbox],[role=switch],[role=slider],h1,h2,h3';
  const dialogs = [...document.querySelectorAll('[role=dialog][aria-modal=true],dialog[open]')];
  const activeDialog = dialogs.filter(el => {
    const box = el.getBoundingClientRect();
    return box.width && box.height && getComputedStyle(el).visibility !== 'hidden';
  }).at(-1);
  const nodes = [...document.querySelectorAll(selectors)].filter(el => !activeDialog || activeDialog.contains(el));
  const path = el => {
    if (el.id) return '#' + CSS.escape(el.id);
    if (el.getAttribute('data-testid')) return '[data-testid="' + CSS.escape(el.getAttribute('data-testid')) + '"]';
    const parts = [];
    while (el && el !== document.body) {
      const siblings = [...el.parentElement.children].filter(n => n.tagName === el.tagName);
      parts.unshift(el.tagName.toLowerCase() + ':nth-of-type(' + (siblings.indexOf(el) + 1) + ')');
      el = el.parentElement;
    }
    return 'body > ' + parts.join(' > ');
  };
  return {url: location.href, title: document.title, total: nodes.length, controls: nodes.map(el => {
    const box = el.getBoundingClientRect();
    if (!box.width || !box.height || getComputedStyle(el).visibility === 'hidden') return null;
    const role = el.getAttribute('role') || ({checkbox:'checkbox',radio:'radio',range:'slider',number:'spinbutton'}[el.type]) || ({A:'link',BUTTON:'button',SELECT:'combobox',H1:'heading',H2:'heading',H3:'heading'}[el.tagName] || 'textbox');
    const name = (el.getAttribute('aria-label') || el.labels?.[0]?.textContent || el.getAttribute('title') || el.textContent || el.getAttribute('placeholder') || '').trim().replace(/\s+/g,' ').slice(0,100);
    if (!name) return null;
    const group = el.closest('tr,[role=row],article,[data-record-id],li');
    const record = group?.querySelector('h2,h3,h4,strong,[data-record-name]')?.textContent?.trim().replace(/\s+/g,' ').slice(0,90) || '';
    const dialog = el.closest('[role=dialog],dialog');
    const dialogName = dialog?.querySelector('h1,h2,h3')?.textContent?.trim() || '';
    return {role,name,tag:el.tagName.toLowerCase(),type:el.getAttribute('type') || '',selector:path(el),record,href:el.href || '',readonly:!!el.readOnly,
      navigation:!!el.closest('nav,[role=navigation],[role=tablist]'), global:!!el.closest('header,[role=banner]'),
      dialog:dialogName, required:!!el.required, disabled:!!el.disabled,
      value:el.tagName === 'SELECT' || ['range','number','date'].includes(el.type) ? el.value : '',
      constraints:Object.fromEntries(['min','max','step','minlength','maxlength','pattern'].filter(key=>el.hasAttribute(key)).map(key=>[key,el.getAttribute(key)])),
      options:el.tagName === 'SELECT' ? [...el.options].map(option=>({label:option.textContent.trim(),value:option.value,disabled:option.disabled})).slice(0,30) : []};
  }).filter(Boolean)};
}"""


def _identify(control, path):
    key = "|".join([*[item["id"] for item in path], control["selector"], control["role"], control["name"], control["record"]])
    return hashlib.sha256(key.encode()).hexdigest()[:20]


def _normalize(snapshot, path=None):
    path = path or []
    controls = []
    for item in snapshot["controls"]:
        if item.get("href") and urlsplit(item["href"]).netloc != urlsplit(snapshot["url"]).netloc:
            continue
        value = {**item, "path": path, "risk": classify_control(item)}
        value["id"] = _identify(value, path)
        controls.append(value)
    return controls


async def _snapshot(page):
    return await page.evaluate(INVENTORY_JS)


def _scoped(controls, target_control):
    if not target_control:
        return controls
    return [item for item in controls if (not item.get("navigation") and not item.get("global"))
            or item["name"] == target_control["name"]]


def _probe_candidates(controls):
    result, seen = [], set()
    for item in controls:
        if item.get("navigation") or item.get("global") or item["role"] not in ("button", "tab", "link"):
            continue
        if item["risk"] not in ("safe", "inspect") or re.search(r"\b(cancel|close|view tasks|back)\b", item["name"], re.I):
            continue
        family = "edit" if item["risk"] == "inspect" else item["name"]
        if family not in seen:
            seen.add(family)
            result.append(item)
    return result


async def _locate(page, control):
    locator = page.locator(control["selector"])
    await locator.first.wait_for(state="visible", timeout=3000)
    if await locator.count() != 1:
        raise ValueError(f'Control {control["name"]} is no longer unique.')
    actual = await locator.evaluate("el => (el.getAttribute('aria-label') || el.labels?.[0]?.textContent || el.getAttribute('title') || el.textContent || el.getAttribute('placeholder') || '').trim().replace(/\\s+/g,' ').slice(0,100)")
    if actual != control["name"]:
        raise ValueError(f'Control {control["name"]} changed since approval.')
    if control.get("record"):
        record = await locator.evaluate("el => el.closest('tr,[role=row],article,[data-record-id],li')?.querySelector('h2,h3,h4,strong,[data-record-name]')?.textContent?.trim().replace(/\\s+/g,' ').slice(0,90) || ''")
        if record != control["record"]:
            raise ValueError("The record changed since approval; no click was made.")
    return locator


async def discover_page(session, approved=None):
    target = session["targetUrl"]
    parts = urlsplit(target)
    origin = f"{parts.scheme}://{parts.netloc}"
    # The caller supplies session state only for this browser operation; it is never persisted in the conversation.
    saved_state = session.get("_storageState")
    should_cancel = session.get("_shouldCancel")
    states = []
    skipped = []
    async def progress(text):
        if session.get("_progress"):
            await session["_progress"](text)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            context = await browser.new_context(storage_state=saved_state)
            await protect_context(context, target, read_only=approved is None)
            page = await context.new_page()
            page.set_default_timeout(3000)
            await page.goto(target, wait_until="domcontentloaded", timeout=20000)
            initial = await _snapshot(page)
            controls = _normalize(initial)
            auth_required = any(item["type"] == "password" for item in initial["controls"])
            target_control = None
            entry_path = []
            target_page = {"name": initial["title"], "url": initial["url"], "entryPath": []}
            if not approved and not auth_required:
                target_control = select_target(controls, session.get("targetName") or session.get("goal", ""))
                if not target_control and session.get("_chooseTarget"):
                    target_id = await session["_chooseTarget"](controls)
                    target_control = next((item for item in controls if item["id"] == target_id and item.get("navigation")), None)
                if target_control:
                    await (await _locate(page, target_control)).click(timeout=5000)
                    await page.wait_for_timeout(150)
                    entry_path = [target_control]
                    initial = await _snapshot(page)
                    controls = _scoped(_normalize(initial, entry_path), target_control)
                    # Keep navigation rooted at the original page, not recursively at itself.
                    controls = [target_control if item["name"] == target_control["name"] and item.get("navigation") else item for item in controls]
                    target_page = {"name": target_control["name"], "url": initial["url"], "entryPath": entry_path}
                    await progress(f'Navigated to {target_control["name"]}. I will inspect this page and its forms to draft tests.')
                elif re.search(r"\b(tab|section|page)\b", session.get("goal", ""), re.I) and not re.search(r"\b(this|current)\s+page\b", session.get("goal", ""), re.I):
                    options = list(dict.fromkeys(item["name"] for item in controls if item.get("navigation")))
                    if options:
                        return {"url": initial["url"], "title": initial["title"], "controls": [], "states": [],
                                "pageOptions": options, "coverage": {"status": "pending"}}
            if approved:
                for predecessor in approved.get("path", []):
                    if should_cancel and await should_cancel():
                        raise ValueError("Exploration cancelled before the approved action.")
                    await (await _locate(page, predecessor)).click(timeout=3000)
                if should_cancel and await should_cancel():
                    raise ValueError("Exploration cancelled before the approved action.")
                await (await _locate(page, approved)).click(timeout=3000)
                state = await _snapshot(page)
                controls = _normalize(state, approved.get("path", []) + [approved])
                states.append({"trigger": approved["name"], "url": state["url"],
                               "controls": [item["name"] for item in controls[:60]]})
            else:
                candidates = _probe_candidates(controls) if not auth_required else []
                checked = 0
                known = {item["id"] for item in controls}
                while candidates and checked < 16:
                    if should_cancel and await should_cancel():
                        skipped.append({"control": "Remaining exploration", "reason": "Cancelled by user."})
                        break
                    control = candidates.pop(0)
                    checked += 1
                    try:
                        probe = await context.new_page()
                        await probe.goto(target, wait_until="domcontentloaded", timeout=15000)
                        for predecessor in control.get("path", []):
                            if should_cancel and await should_cancel():
                                break
                            await (await _locate(probe, predecessor)).click(timeout=2500)
                        if should_cancel and await should_cancel():
                            await probe.close()
                            break
                        await (await _locate(probe, control)).click(timeout=2500)
                        state = await _snapshot(probe)
                        nested = _scoped(_normalize(state, control.get("path", []) + [control]), target_control)
                        states.append({"trigger": control["name"], "url": state["url"],
                                       "controls": [item["name"] for item in nested[:60]]})
                        controls.extend(item for item in nested if item["id"] not in known)
                        known.update(item["id"] for item in nested)
                        await progress(f'Inspected {control["name"]}: found {len(nested)} controls. No form was submitted.')
                        for field in [item for item in nested if item.get("dialog") and item["role"] == "combobox" and not item.get("disabled")][:3]:
                            for option in field.get("options", [])[:8]:
                                if should_cancel and await should_cancel():
                                    break
                                try:
                                    before = await _snapshot(probe)
                                    await (await _locate(probe, field)).select_option(value=option["value"], timeout=1500)
                                    variation = await _snapshot(probe)
                                    previous = {item["selector"]: item for item in before["controls"]}
                                    effects = [{key: item.get(key) for key in ("name", "disabled", "value")}
                                        for item in variation["controls"] if item.get("dialog") == field["dialog"] and any(
                                            item.get(key) != previous.get(item["selector"], {}).get(key) for key in ("disabled", "value"))]
                                    states.append({"trigger": f'{control["name"]}: {field["name"]} = {option["label"]}',
                                        "dialog": field["dialog"], "controlName": field["name"], "option": option, "effects": effects,
                                        "url": variation["url"], "fields": [{key: item.get(key) for key in ("name", "role", "disabled", "value", "required")}
                                            for item in variation["controls"] if item.get("dialog") and item["role"] in ("textbox", "combobox", "slider", "spinbutton")]})
                                except Exception as error:
                                    skipped.append({"control": field["name"], "reason": f'Could not inspect option {option["label"]}: {str(error)[:80]}'})
                                    break
                        await probe.close()
                    except Exception as error:
                        skipped.append({"control": control["name"], "reason": str(error)[:140]})
                        if "probe" in locals() and not probe.is_closed():
                            await probe.close()
                if candidates:
                    skipped.append({"control": "Additional controls", "reason": f"{len(candidates)} safe buttons exceeded the exploration limit."})
            screenshot = None
            if not approved:
                ARTIFACTS.mkdir(parents=True, exist_ok=True)
                name = f"page-agent-{uuid.uuid4()}.png"
                await page.screenshot(path=str(ARTIFACTS / name), full_page=True)
                screenshot = {"urlPath": f"/screenshots/{name}"}
            return {"url": initial["url"], "title": initial["title"], "controls": controls,
                    "targetPage": target_page, "features": page_features(controls),
                    "authRequired": auth_required,
                    "states": states, "coverage": {"status": "partial",
                    "inspected": len(controls), "skipped": skipped, "totalOnInitialPage": initial["total"]},
                    "screenshot": screenshot}
        finally:
            await browser.close()
