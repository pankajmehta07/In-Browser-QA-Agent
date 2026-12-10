const interactiveRoles = new Set(["button", "link", "textbox", "combobox"]);

export function auditAccessibility(snapshot = []) {
  const issues = [];
  const warnings = [];
  const passed = [];

  auditMissingNames(snapshot, issues, passed);

  return {
    status: issues.length ? "warning" : "passed",
    score: calculateScore(issues.length, warnings.length),
    issueCount: issues.length,
    warningCount: warnings.length,
    passedCount: passed.length,
    issues,
    warnings,
    passed,
  };
}

function auditMissingNames(snapshot, issues, passed) {
  const interactiveElements = snapshot.filter((element) =>
    interactiveRoles.has(element.role),
  );

  for (const element of interactiveElements) {
    if (!element.name || !element.name.trim()) {
      issues.push({
        rule: "missing_accessible_name",
        severity: "issue",
        message: `${element.role} has no accessible name.`,
        selector: element.selector,
        element,
      });
    } else {
      passed.push({
        rule: "has_accessible_name",
        message: `${element.role} "${element.name}" has an accessible name.`,
        selector: element.selector,
      });
    }
  }
}

function calculateScore(issueCount, warningCount) {
  const rawScore = 100 - issueCount * 25 - warningCount * 8;
  return Math.max(0, rawScore);
}
