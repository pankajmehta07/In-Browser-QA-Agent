import assert from "node:assert/strict";
import test from "node:test";
import { parseInstruction } from "../src/parser.js";

const cases = [
  ["Go to Users.", { action: "goto", target: "Users" }],
  ["Type Maya Chen into Name.", { action: "type", value: "Maya Chen", target: "Name" }],
  ["Clear Search users.", { action: "clear", target: "Search users" }],
  ["Click Add User.", { action: "click", target: "Add User" }],
  ["Double click Update Plan.", { action: "double_click", target: "Update Plan" }],
  ["Select QA Engineer from Role.", { action: "select", value: "QA Engineer", target: "Role" }],
  ["Check Weekly digest.", { action: "check", target: "Weekly digest" }],
  ["Uncheck Email reports.", { action: "uncheck", target: "Email reports" }],
  ["Press Enter in Search users.", { action: "press", value: "Enter", target: "Search users" }],
  ["Press Escape.", { action: "press_escape" }],
  ["Click on PDF.", { action: "click", target: "PDF" }],
  ["Hover over Notifications.", { action: "hover", target: "Notifications" }],
  ["Wait for Team Members.", { action: "wait_for", target: "Team Members" }],
  ["Check that Users is visible.", { action: "check_visible", target: "Users" }],
  ["Check that Add User is hidden.", { action: "check_hidden", target: "Add User" }],
  ["Check that Email contains user@example.com.", { action: "check_contains", target: "Email", value: "user@example.com" }],
  ["Check that page title contains Demo Target App.", { action: "check_page_title", value: "Demo Target App" }],
  ["Check that Current Plan has text Pro.", { action: "check_text", target: "Current Plan", value: "Pro" }],
  ["Check that Job Title equals QA Lead.", { action: "check_value", target: "Job Title", value: "QA Lead" }],
  ["Check that Save Profile is enabled.", { action: "check_enabled", target: "Save Profile" }],
  ["Check that Locked action is disabled.", { action: "check_disabled", target: "Locked action" }],
  ["Check that Weekly digest is checked.", { action: "check_checked", target: "Weekly digest" }],
  ["Check that Weekly digest is unchecked.", { action: "check_unchecked", target: "Weekly digest" }],
  ["Check that finding axe:label on / is resolved.", { action: "check_finding", rule: "axe:label", location: "/" }],
  ["Check that every form field has an accessible label.", { action: "check_finding", rule: "axe:label", location: "current" }],
  ["Check that this page has a document title.", { action: "check_finding", rule: "missing_title", location: "current" }],
  ["Check that accessibility issue \"Some axe issue\" is absent.", { action: "check_accessibility_issue", target: "Some axe issue" }],
];

test("parses every supported action into a validated step", () => {
  for (const [instruction, expected] of cases) {
    assert.deepEqual(parseInstruction(instruction), [expected]);
  }
});

test("rejects unsupported instructions before browser execution", () => {
  assert.throws(
    () => parseInstruction("Make the application better."),
    /Unsupported instruction line/,
  );
  assert.throws(
    () => parseInstruction("Check that finding made_up_rule on / is resolved."),
    /unknown finding rule/,
  );
});

test("does not mistake a multi-action request for one control name", () => {
  for (const instruction of [
    "Check login flow using Email: user@example.com and password: password123 . Create New Project named Rudra.",
    "Go to Login and enter user@example.com into Email.",
    "Click Login, then go to Projects.",
    "Check the login flow.",
  ]) {
    assert.throws(() => parseInstruction(instruction), /Unsupported instruction line/);
  }
});

test("requires at least one instruction", () => {
  assert.throws(() => parseInstruction("\n\n"), /At least one instruction/);
});
