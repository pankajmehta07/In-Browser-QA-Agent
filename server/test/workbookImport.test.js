import assert from "node:assert/strict";
import test from "node:test";
import { parseDefects, parseTestCases } from "../src/workbookImport.js";

test("imports module test cases without treating cover rows as cases", () => {
  const records = parseTestCases([{
    sheet: "User Login ",
    data: [
      ["Project Name", "TabFlux"],
      ["Scenario TID", "Scenario Description", "Test Case ID", "Pre Condition", "Steps to Execute", "Expected Result", "Actual Result", "Status", "Misc (Comments)"],
      ["S1", "Successful sign in", "TC_SI_001", "Registered user", "Enter email", "OTP sent", "OTP received", "Pass", ""],
    ],
  }]);
  assert.equal(records.length, 1);
  assert.deepEqual(records[0], {
    id: "TC_SI_001", module: "User Login", title: "Successful sign in",
    precondition: "Registered user", steps: "Enter email", expected: "OTP sent",
    actual: "OTP received", status: "Pass", comments: "",
  });
});

test("imports defect findings with severity and expected behavior", () => {
  const records = parseDefects([{
    sheet: "Findings",
    data: [
      ["ID", "Severity", "Finding", "Where", "What happens", "Expected", "Status"],
      [1, "Critical", "Dead route", "/dashboard", "Returns 404", "Page opens", "Open"],
    ],
  }]);
  assert.equal(records.length, 1);
  assert.equal(records[0].severity, "Critical");
  assert.equal(records[0].observed, "Returns 404");
});
