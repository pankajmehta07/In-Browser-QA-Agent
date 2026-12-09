"""Read-only control contracts in disposable local Chromium documents."""
import os
import unittest

from core.browser import launch_browser, close_browser
from extractors.accessibility import extract_accessibility_tree


@unittest.skipUnless(os.getenv("RUN_PLAN_BROWSER_TESTS") == "1", "Opt-in Chromium")
class WorkflowObservationTests(unittest.IsolatedAsyncioTestCase):
    async def test_cli_link_and_container_evidence_survives_control_metadata_extension(self):
        session = await launch_browser()
        self.addAsyncCleanup(close_browser, session)
        await session.page.set_content('''<a href="https://fixture.test/contact">Contact</a>
            <dialog open aria-label="Create record"><label>Name<input required></label>
            <button>Create</button></dialog>''')
        snapshot = await extract_accessibility_tree(session.page)
        self.assertEqual(next(node for node in snapshot.nodes if node.name == "Contact").href,
                         "https://fixture.test/contact")
        create = next(node for node in snapshot.nodes if node.name == "Create")
        self.assertEqual((create.scope.role, create.scope.name), ("dialog", "Create record"))
        self.assertIn(create.scope, snapshot.containers)

    async def test_options_constraints_and_duplicate_controls_are_observed_without_values(self):
        session = await launch_browser()
        self.addAsyncCleanup(close_browser, session)
        await session.page.set_content('''<label for="owner">Owner</label><select id="owner"><option value="a">Alice</option>
          <optgroup disabled><option value="b">Bob</option></optgroup></select>
          <label>Due date<input type="date" min="2026-01-01" max="2026-12-31"></label>
          <label>Progress<input type="range" min="0" max="100"></label>
          <label>Secret<input type="password" value="do-not-copy"></label>
          <fieldset disabled><label>Name<input></label></fieldset>
          <button>Duplicate</button><button>Duplicate</button>''')
        snapshot = await extract_accessibility_tree(session.page)
        owner = next(node for node in snapshot.nodes if node.name == "Owner")
        self.assertEqual(owner.options, [{"label": "Alice", "value": "a", "disabled": False},
                                         {"label": "Bob", "value": "b", "disabled": True}])
        due = next(node for node in snapshot.nodes if node.name == "Due date")
        self.assertEqual((due.input_type, due.minimum, due.maximum), ("date", "2026-01-01", "2026-12-31"))
        self.assertEqual(sum(node.name == "Duplicate" for node in snapshot.nodes), 2)
        self.assertTrue(next(node for node in snapshot.nodes if node.name == "Name").disabled)
        self.assertNotIn("do-not-copy", str(snapshot))
