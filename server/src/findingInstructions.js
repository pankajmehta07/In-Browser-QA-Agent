const instructionsByRule = new Map([
  ["page_unreachable", "Check that this page opens successfully."],
  ["http_error", "Check that this page returns a successful HTTP status."],
  ["page_unstable", "Check that this page finishes loading without unexpected navigation."],
  ["missing_title", "Check that this page has a document title."],
  ["missing_meta_description", "Check that this page has a meta description."],
  ["missing_canonical", "Check that this page has a canonical URL."],
  ["h1_count", "Check that this page has exactly one primary heading."],
  ["missing_og_title", "Check that this page has an Open Graph title."],
  ["horizontal_overflow", "Check that the mobile page has no horizontal overflow."],
  ["touch_target_small", "Check that visible touch targets are at least 44 pixels."],
  ["console_error", "Check that this page has no browser console errors."],
  ["failed_request", "Check that this page has no failed resource requests."],
  ["performance_ttfb", "Check that the initial response begins within 800 milliseconds."],
  ["performance_weight", "Check that the initial page transfers less than 5 MB."],
  ["performance_lcp", "Check that largest contentful paint is within 2.5 seconds."],
  ["performance_cls", "Check that cumulative layout shift is at most 0.1."],
  ["ssl_certificate_error", "Check that this page has a valid TLS certificate."],
  ["ssl_insecure_transport", "Check that this public page uses HTTPS."],
  ["ssl_mixed_content", "Check that this page loads no insecure HTTP resources."],
  ["ssl_password_form_http", "Check that password fields are served over HTTPS."],
  ["ssl_password_form_insecure_action", "Check that password forms submit only to HTTPS endpoints."],
  ["security_header_content_security_policy", "Check that the response has a Content-Security-Policy header."],
  ["security_header_x_content_type_options", "Check that the response has an X-Content-Type-Options header."],
  ["security_header_referrer_policy", "Check that the response has a Referrer-Policy header."],
  ["security_header_strict_transport_security", "Check that the response has a Strict-Transport-Security header."],
  ["security_header_x_frame_options", "Check that the response has frame protection."],
  ["security_header_cookie_flags", "Check that session cookies have protective flags."],
  ["security_header_weak_script_policy", "Check that the script policy avoids risky execution sources."],
  ["security_header_hsts_disabled", "Check that HSTS has a positive max-age."],
  ["security_content_secret", "Check that this page exposes no credential-like value."],
  ["security_content_stack", "Check that this page shows no internal stack trace."],
  ["security_content_source_map", "Check that this page exposes no source map reference."],
  ["form_required_field", "Check that required fields block empty submission."],
  ["button_no_effect", "Check that the tested button updates its visible state."],
  ["session_lost_on_reload", "Check that the signed-in session survives a reload."],
  ["axe:label", "Check that every form field has an accessible label."],
  ["axe:link-name", "Check that every link has an accessible name."],
  ["axe:button-name", "Check that every button has an accessible name."],
  ["axe:image-alt", "Check that every image has alternative text."],
  ["axe:color-contrast", "Check that text has sufficient color contrast."],
  ["axe:document-title", "Check that the document has an accessible title."],
  ["axe:html-has-lang", "Check that the page declares its language."],
  ["axe:region", "Check that content is inside landmark regions."],
]);

const rulesByInstruction = new Map(
  [...instructionsByRule].map(([rule, instruction]) => [instruction.slice(0, -1).toLowerCase(), rule]),
);

export function instructionForFinding({ rule, title }) {
  if (instructionsByRule.has(rule)) return instructionsByRule.get(rule);
  if (rule.startsWith("axe:") && title) return `Check that accessibility issue "${title.replaceAll('"', "'")}" is absent.`;
  return null;
}

export function parseFindingInstruction(cleanLine) {
  const rule = rulesByInstruction.get(cleanLine.toLowerCase());
  if (rule) return { action: "check_finding", rule, location: "current" };

  const match = cleanLine.match(/^check that accessibility issue "(.+)" is absent$/i);
  if (match) return { action: "check_accessibility_issue", target: match[1] };
  return null;
}
