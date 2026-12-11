const categories = {
  availability: { label: "Availability", toolId: "dead_link_checker", cause: "A route, redirect, or upstream service may be unavailable." },
  accessibility: { label: "Accessibility", toolId: "accessibility_audit", cause: "The reported element may not expose the semantics or contrast required by the accessibility rule." },
  responsive: { label: "Responsive layout", toolId: "responsive_layout_checker", cause: "An element may have a fixed width or fail to wrap at the tested viewport." },
  runtime: { label: "Browser errors", toolId: "console_watcher", cause: "A script or dependency may be throwing during page load." },
  network: { label: "Network", toolId: "network_monitor", cause: "A resource may be missing, blocked, or unreachable from the browser." },
  seo: { label: "Page metadata", toolId: "seo_metadata_checker", cause: "The page template may not set route-specific document metadata." },
  forms: { label: "Form validation", toolId: "form_validator", cause: "The form may accept invalid input or fail to explain what needs correction." },
  interactions: { label: "Button interactions", toolId: "button_click_checker", cause: "A control may not produce the expected visible state change." },
  authentication: { label: "Authentication", toolId: "login_flow_checker", cause: "The login or session state may not be preserved by the application." },
  performance: { label: "Performance", toolId: "performance_audit", cause: "A slow response or oversized resource may delay rendering." },
  security: { label: "Security", toolId: "security_headers_audit", cause: "A transport or response policy may be missing or misconfigured." },
};

const findingRules = new Set([
  "page_unreachable", "http_error", "page_unstable", "missing_title",
  "horizontal_overflow", "touch_target_small", "console_error", "failed_request",
  "performance_ttfb", "performance_weight", "performance_lcp", "performance_cls",
  "ssl_certificate_error", "ssl_insecure_transport", "ssl_mixed_content", "ssl_password_form_http", "ssl_password_form_insecure_action",
  "security_header_content_security_policy", "security_header_x_content_type_options",
  "security_header_referrer_policy", "security_header_strict_transport_security",
  "security_header_x_frame_options", "security_header_cookie_flags", "security_header_weak_script_policy", "security_header_hsts_disabled",
  "security_content_secret", "security_content_stack", "security_content_source_map",
  "sql_injection_error_indicator",
  "missing_meta_description", "missing_canonical", "h1_count", "missing_og_title",
  "form_required_field", "button_no_effect", "session_lost_on_reload",
]);

export function isSupportedFindingRule(rule) {
  return findingRules.has(rule) || /^axe:[a-z0-9-]+$/.test(rule);
}

export const passiveChecks = Object.freeze([
  ...["availability", "accessibility", "responsive", "runtime", "network", "seo"].map((category) => ({
    id: categories[category].toolId, category, label: categories[category].label, mode: "passive",
  })),
  { id: "touch_target_checker", category: "responsive", label: "Touch targets", mode: "passive" },
  { id: "performance_audit", category: "performance", label: "Performance", mode: "passive" },
  { id: "ssl_audit", category: "security", label: "TLS and mixed content", mode: "passive" },
  { id: "security_headers_audit", category: "security", label: "Security headers", mode: "passive" },
  { id: "security_content_audit", category: "security", label: "Exposed content", mode: "passive" },
]);

export const activeChecks = Object.freeze([
  { id: "form_validator", category: "forms", label: "Form validation", mode: "active" },
  { id: "button_click_checker", category: "interactions", label: "Button interactions", mode: "active" },
  { id: "login_flow_checker", category: "authentication", label: "Login flow", mode: "active" },
  { id: "session_persistence_checker", category: "authentication", label: "Session persistence", mode: "active" },
  { id: "sql_injection_checker", category: "security", label: "SQL injection error probe", mode: "active" },
]);

export function classifyFinding(rule) {
  const category = rule.startsWith("axe:") ? "accessibility"
    : ["page_unreachable", "http_error", "page_unstable"].includes(rule) ? "availability"
    : ["horizontal_overflow", "touch_target_small"].includes(rule) ? "responsive"
    : rule === "console_error" ? "runtime"
    : rule === "failed_request" ? "network"
    : rule.startsWith("performance_") ? "performance"
    : rule.startsWith("ssl_") || rule.startsWith("security_") || rule.startsWith("sql_") ? "security"
    : rule.startsWith("form_") ? "forms"
    : rule.startsWith("button_") ? "interactions"
    : rule.startsWith("login_") || rule.startsWith("session_") ? "authentication"
    : "seo";
  const toolId = rule === "touch_target_small" ? "touch_target_checker"
    : rule.startsWith("ssl_") ? "ssl_audit"
    : rule.startsWith("security_content_") ? "security_content_audit"
    : rule.startsWith("security_header_") ? "security_headers_audit"
    : rule.startsWith("sql_") ? "sql_injection_checker"
    : rule.startsWith("session_") ? "session_persistence_checker"
    : categories[category].toolId;
  return { category, ...categories[category], toolId };
}

export function buildCategorySuites(issues) {
  return Object.entries(categories).flatMap(([category, details]) => {
    const matching = issues.filter((issue) => issue.category === category);
    if (!matching.some((issue) => issue.suite.cases.length)) return [];
    return [{
      id: category,
      category,
      name: `${details.label} regression`,
      severity: matching[0].severity,
      findingIds: matching.map((issue) => issue.id),
      cases: matching.flatMap((issue) => issue.suite.cases.map((testCase) => ({
        ...testCase,
        findingId: issue.id,
        findingTitle: issue.title,
        url: issue.url,
      }))),
    }];
  }).sort((a, b) => ["Critical", "Major", "Minor"].indexOf(a.severity) - ["Critical", "Major", "Minor"].indexOf(b.severity));
}
