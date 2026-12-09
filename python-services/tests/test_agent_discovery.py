import copy
import unittest
import os
from unittest.mock import patch

from core.agent_frontier import frontier, attempted, rule_decision
from core.agent_evidence import remember, decision_payload, decision_schema, validate_decision


TARGET = "https://staging.example/"


def state(identity, controls, path=None):
    return {"id": identity, "structuralKey": identity, "url": TARGET, "title": "Workspace", "controls": controls, "path": path or []}


def graph(states):
    return {"states": states, "edges": [], "attempts": [], "skipped": []}


def link(identity, href):
    return {"id": identity, "name": "Results", "tag": "a", "role": "link", "href": TARGET + href, "navigation": True}


class DiscoveryContracts(unittest.TestCase):
    def test_leaf_does_not_terminate_other_branches(self):
        leaf = state("leaf", [link("end", "/end")], [{}, {}, {}])
        root = state("root", [link("continue", "/continue")])
        payload = decision_payload(graph([root, leaf]), leaf, "Test results", 3)
        self.assertTrue(payload["currentLeaf"])
        self.assertIn("root", decision_schema(payload)["properties"]["stateId"]["enum"])
        self.assertNotIn("leaf", decision_schema(payload)["properties"]["stateId"]["enum"])

    def test_anonymous_discovery_cannot_silently_enable_credentials_or_write_posts(self):
        from core.agent_browser import BrowserObserver
        for options in [{"readonly": False}, {"storage_state": {}}, {"read_posts": ["/search"]}]:
            with self.subTest(options=options), self.assertRaises(ValueError):
                BrowserObserver(TARGET, **options)

    def test_discovery_requires_its_own_origin_authorization(self):
        from core.agent_browser import DiscoveryPolicy
        with patch.dict(os.environ, {"ENABLE_PAGE_AGENT": "false"}), self.assertRaises(ValueError):
            DiscoveryPolicy.from_env(TARGET)
        with patch.dict(os.environ, {"ENABLE_PAGE_AGENT": "true", "AGENT_ALLOWED_ORIGINS": "https://other.example"}), self.assertRaises(ValueError):
            DiscoveryPolicy.from_env(TARGET)

    def test_frontier_keeps_distinct_options_and_bounds_other_states(self):
        select = {"id": "filter", "name": "Filter", "tag": "select", "role": "combobox", "options": [
            {"label": "First", "value": "one", "ref": "@one"}, {"label": "Second", "value": "two", "ref": "@two"}]}
        data = graph([state("one", [select]), *[state(str(i), [link(str(j), f"?page={j}#tab{i}") for j in range(10)]) for i in range(4)]])
        data["attempts"].append({"stateId": "one", "controlRef": "filter", "action": "select", "value": "@one"})
        offers = frontier(data, "current", TARGET, 3)
        self.assertEqual(len(offers), 3)
        self.assertTrue(all(len(item["controls"]) <= 8 for item in offers))
        self.assertEqual(offers[0]["controls"][0]["untriedOptions"], ["@two"])

    def test_rule_discovery_does_not_collapse_spa_siblings_or_other_dropdown_options(self):
        first = state("one", [link("a", "?page=1"), link("b", "?page=2")])
        data = graph([first])
        data["edges"].append({"action": {"stateId": "one", "controlRef": "a", "action": "click", "value": ""}})
        choice = rule_decision(data, first, False, TARGET, "Test results", 3)
        self.assertEqual(choice["controlRef"], "b")
        select = {"id": "filter", "name": "Filter", "tag": "select", "role": "combobox", "options": [
            {"label": "First", "value": "one", "ref": "@one"}, {"label": "Second", "value": "two", "ref": "@two"}]}
        current = state("filtered", [select])
        data = graph([current]); data["attempts"].append({"stateId": "filtered", "controlRef": "filter", "action": "select", "value": "@one"})
        self.assertEqual(rule_decision(data, current, False, TARGET, "Test filters", 3)["value"], "@two")

    def test_snapshots_keep_first_canonical_path_and_never_overwrite_evidence(self):
        data = graph([])
        first = state("one", [link("a", "?page=1")]); first["structuralKey"] = "same"
        remember(data, first, [{"first": True}])
        changed = {**copy.deepcopy(first), "id": "two"}
        remember(data, changed, [{"detour": True}])
        first["controls"].clear()
        self.assertEqual(data["states"][0]["controls"][0]["id"], "a")
        self.assertEqual(data["states"][1]["path"], [{"first": True}])

    def test_schema_and_pairing_are_derived_from_exact_compacted_payload(self):
        current = state("current", [link(str(i), f"?page={i}") for i in range(200)])
        other = state("other", [link("elsewhere", "/else")])
        payload = decision_payload(graph([current, other]), current, "Test results", 3, max_bytes=3000)
        self.assertLessEqual(len(__import__("json").dumps(payload, ensure_ascii=True).encode()), 3000)
        schema = decision_schema(payload)
        ids = {control["id"] for item in payload["observations"] for control in item["controls"]}
        ids |= {control["id"] for item in payload["frontier"] for control in item["controls"]}
        self.assertEqual(set(schema["properties"]["controlRef"]["enum"]), ids | {""})
        decision = {"action": "interact", "stateId": "current", "controlRef": "elsewhere", "value": "", "question": "", "reason": "Inspect", "intent": "navigate"}
        with self.assertRaises(ValueError):
            validate_decision(decision, payload)
