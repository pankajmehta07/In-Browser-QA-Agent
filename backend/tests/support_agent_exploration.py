"""Deterministic fixtures for agent v2 exploration tests.

No network, no Chromium, no real model. The agent under test is the real
GeneralizedAgent, AgentState (token reservations), inspection policy and grounding.
Only the browser, the model provider and the record store are replaced.
"""

import asyncio
import copy
import json
from backend.agent_browser import StaleControlError
from backend.agent_contracts import public_url
from backend.agent_v2 import GeneralizedAgent
TARGET = "https://site.test/"


class MemoryStore:
    team_id = "team"

    def __init__(self):
        self.records, self.secrets = {}, {}

    async def get_record(self, kind, key):
        return copy.deepcopy(self.records.get((kind, key)))

    async def put_record(self, kind, key, value):
        self.records[(kind, key)] = copy.deepcopy(value)

    async def list_records(self, kind, limit=100):
        return [copy.deepcopy(v) for (k, _), v in self.records.items() if k == kind][:limit]

    async def read_secret(self, key):
        return self.secrets.get(key)

    async def put_secret(self, key, value):
        self.secrets[key] = value


# ---- fake website -----------------------------------------------------------------

def ctl(name, role="button", *, to=None, href="", dialog="", navigation=False, record="", tag=None, fail=None):
    return {"name": name, "role": role, "to": to, "href": href, "dialog": dialog, "navigation": navigation,
            "record": record, "tag": tag or ("a" if href else "button"), "fail": fail}


def link(name, to, path):
    return ctl(name, "link", to=to, href=TARGET.rstrip("/") + path, navigation=True)


class Site:
    """pages: key -> {id, title, url, controls:[ctl...]}. Mutable so tests can drift it."""

    def __init__(self, pages, root="home", settle=None):
        self.pages, self.root, self.settle = pages, root, settle or {}

    @staticmethod
    def standard():
        nav = lambda: [link("Home", "home", "/"), link("Projects", "projects", "/projects"), link("Tasks", "tasks", "/tasks")]
        return Site({
            "home": {"id": "home", "title": "Home", "url": TARGET, "controls": [ctl("Dashboard", "heading"), *nav()[1:]]},
            "projects": {"id": "projects", "title": "Projects", "url": TARGET + "projects",
                         "controls": [*nav(), ctl("Add project", to="add_project")]},
            "add_project": {"id": "add_project", "title": "Projects", "url": TARGET + "projects", "dialog": "New project",
                            "controls": [ctl("Project name", "textbox", tag="input", dialog="New project"),
                                         ctl("Close", to="projects", dialog="New project")]},
            "tasks": {"id": "tasks", "title": "Tasks", "url": TARGET + "tasks",
                      "controls": [*nav(), ctl("Add task", to="add_task")]},
            "add_task": {"id": "add_task", "title": "Tasks", "url": TARGET + "tasks", "dialog": "New task",
                         "controls": [ctl("Task title", "textbox", tag="input", dialog="New task"),
                                      ctl("Close", to="tasks", dialog="New task")]},
        })

    @staticmethod
    def hub(names=("a", "b", "c")):
        pages = {"home": {"id": "home", "title": "Home", "url": TARGET, "controls": [
            link(n.upper(), n, "/" + n) for n in names]}}
        for n in names:
            pages[n] = {"id": n, "title": n.upper(), "url": TARGET + n, "controls": [ctl("Info " + n, "heading")]}
        return Site(pages)

    @staticmethod
    def chain(length=6):
        pages = {}
        for i in range(length):
            nxt = f"p{i + 1}"
            controls = [link("Next", nxt, "/" + nxt)] if i < length - 1 else [ctl("End", "heading")]
            pages[f"p{i}"] = {"id": f"p{i}", "title": f"Page {i}", "url": TARGET + f"p{i}", "controls": controls}
        return Site(pages, root="p0")


class FakeBrowser:
    """Implements the BrowserObserver surface the agent uses. Records every call."""
    instances = []

    def __init__(self, target, *, storage_state=None, read_posts=(), readonly=True, headless=True, site=None):
        self.target, self.blocked, self.log = target, [], []
        self.site = site or type(self).site
        self.where, self.loading = self.site.root, None
        type(self).instances.append(self)

    site = None

    async def __aenter__(self):
        self.log.append(("open",))
        return self

    async def __aexit__(self, *_):
        return None

    async def visit(self, url):
        self.log.append(("visit", url))
        self.where, self.loading = self.site.root, None

    async def observe(self):
        key = self.loading or self.where
        self.loading = None
        page = self.site.pages[key]
        self.log.append(("observe", page["id"]))
        controls = []
        for index, spec in enumerate(page["controls"]):
            controls.append({
                "id": f"{page['id']}/{index}", "name": spec["name"], "rawName": spec["name"], "record": spec["record"],
                "rawRecord": spec["record"], "selector": f"{spec['name']}|{spec['record']}", "tag": spec["tag"], "type": "button" if spec["tag"] == "button" else "",
                "role": spec["role"], "disabled": False, "readonly": False, "required": False, "constraints": {},
                "checked": None, "empty": None, "valid": None, "options": [], "href": spec["href"], "download": False,
                "inForm": False, "navigation": spec["navigation"], "dialog": spec["dialog"] or page.get("dialog", ""),
                "submit": False, "popup": "", "frameUrl": TARGET, "frameName": "", "mainFrame": True})
        return {"id": page["id"], "url": public_url(page["url"]), "navigationUrl": page["url"], "title": page["title"],
                "controls": controls, "truncated": False}

    async def act(self, step, control, *, inspection_intent=None):
        spec = next((c for c in self.site.pages[self.where]["controls"]
                     if f"{c['name']}|{c['record']}" == control["selector"]), None)
        self.log.append(("act", step["action"], control["name"], spec is not None))
        if spec is None or spec["fail"] == "stale":
            raise StaleControlError("The observed control changed. Re-observe before acting.")
        if spec["fail"] == "timeout":
            if spec["to"]:
                self.where = spec["to"]
            raise RuntimeError("click timed out after dispatch")
        if spec["to"]:
            dest = spec["to"]
            if dest in self.site.settle:
                self.loading = self.site.settle[dest]
            self.where = dest

    def acts(self):
        return [entry for entry in self.log if entry[0] == "act"]


# ---- scripted model -----------------------------------------------------------------

def decide(action="finish", state="", control="", *, interaction="click", intent="navigate", question=""):
    return {"action": action, "stateId": state, "controlRef": control, "value": "", "question": question,
            "reason": "scripted", "intent": intent, "inputKind": "clarification", "interaction": interaction}


EMPTY_BATCH = {"cases": [], "questions": [], "inputKind": "clarification", "coverageComplete": True, "remainingObjectives": []}


def offered(payload):
    """Every (stateId, control) the explorer could legitimately choose, current state first."""
    current = payload["currentState"]
    out = []
    if not payload.get("currentLeaf"):
        for state in payload["observations"]:
            if state["id"] == current:
                out += [(state["id"], c) for c in state["controls"]]
    for item in payload.get("frontier", []):
        out += [(item["stateId"], c) for c in item["controls"]]
    return out


def pick(payload, name, state=None, *, intent="navigate", interaction="click", action="interact"):
    for sid, control in offered(payload):
        if control["name"] == name and (state is None or sid == state):
            return decide(action, sid, control["id"], intent=intent, interaction=interaction)
    raise AssertionError(f"{name!r} not offered; offered={[(s, c['name']) for s, c in offered(payload)]}")


class FakeAI:
    api_key, base_url, atomic_budget = "key", "", False
    models = {"parse": "fake-parse", "workflow": "fake-plan"}

    def __init__(self, explorer, tokens=(100, 50)):
        self.explorer, self.tokens, self.calls = explorer, tokens, []

    async def generate(self, name, payload, schema, *, model, output_limit, validate, **_):
        role = name.removeprefix("agent_")
        self.calls.append({"role": role, "payload": copy.deepcopy(payload), "schema": copy.deepcopy(schema),
                           "bytes": len(json.dumps(payload))})
        value = self.explorer(payload, schema, self) if role == "explore" else EMPTY_BATCH
        return {"value": validate(value), "metadata": {"model": model, "inputTokens": self.tokens[0], "outputTokens": self.tokens[1]}}

    def explore_calls(self):
        return [c for c in self.calls if c["role"] == "explore"]


def scripted(*steps):
    """Each step is a decision dict or a callable(payload) -> decision. After the list: finish."""
    queue = list(steps)

    def explorer(payload, schema, ai):
        if not queue:
            return decide("finish")
        step = queue.pop(0)
        return step(payload) if callable(step) else step
    return explorer


class Harness:
    def __init__(self, site=None, explorer=None, tokens=(100, 50)):
        class SessionBrowser(FakeBrowser):
            instances = []
        SessionBrowser.site = site or Site.standard()
        self.browser_factory = SessionBrowser
        self.store = MemoryStore()
        self.ai = FakeAI(explorer or scripted(), tokens)
        self.agent = GeneralizedAgent(self.store, self.ai, browser_factory=SessionBrowser)
        self.site = SessionBrowser.site

    async def start(self, **options):
        options = {"profile": "planner_only", "exploration": "model", **options}
        session = await self.agent.create(TARGET, "Test the projects page", True, False, options)
        self.identity = session["id"]
        return session

    async def run(self, **options):
        await self.start(**options)
        return await self.advance()

    async def advance(self):
        return await self.agent.advance(self.identity)

    def acts(self):
        return [a for browser in self.browser_factory.instances for a in browser.acts()]

    def logs(self):
        return [entry for browser in self.browser_factory.instances for entry in browser.log]


def run(coro):
    return asyncio.run(coro)


def state_ids(session):
    return {s["id"] for s in session["graph"]["states"]}


def skipped_reasons(session):
    return [item.get("reason") for item in session["graph"]["skipped"]]
