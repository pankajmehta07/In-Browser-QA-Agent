const localHosts = new Set(["localhost", "127.0.0.1", "[::1]"]);

function finding(rule, severity, title, observed, expected, recommendation, evidence) {
  return { rule, severity, title, observed, expected, recommendation, evidence };
}

export async function runAdditionalPassiveCheck(id, { page, response, url }) {
  if (id === "touch_target_checker") {
    const small = await page.evaluate(() => [...document.querySelectorAll('button, a[href], input, select, textarea, [role="button"]')]
      .filter((element) => {
        const rect = element.getBoundingClientRect();
        const style = getComputedStyle(element);
        return rect.width > 0 && rect.height > 0 && style.visibility !== "hidden" && style.display !== "none" && !element.disabled && (rect.width < 44 || rect.height < 44);
      })
      .slice(0, 5)
      .map((element) => ({
        name: element.getAttribute("aria-label") || element.innerText?.trim().slice(0, 50) || element.tagName.toLowerCase(),
        width: Math.round(element.getBoundingClientRect().width),
        height: Math.round(element.getBoundingClientRect().height),
      })));
    return small.length ? [finding("touch_target_small", "Minor", "Small touch targets", `${small.length} visible controls are below 44 x 44 CSS pixels.`, "Interactive controls have usable touch areas.", "Increase the control hit area or spacing without changing the visual label.", JSON.stringify(small))] : [];
  }

  if (id === "performance_audit") {
    const metrics = await page.evaluate(() => {
      const navigation = performance.getEntriesByType("navigation")[0];
      const resources = performance.getEntriesByType("resource");
      return {
        ttfb: navigation ? Math.round(navigation.responseStart - navigation.requestStart) : null,
        transferredBytes: resources.reduce((sum, resource) => sum + (resource.transferSize || 0), navigation?.transferSize || 0),
        resourceCount: resources.length,
        lcp: window.__qaPerformance?.lcp ?? null,
        cls: window.__qaPerformance?.cls ?? null,
      };
    });
    if (metrics.ttfb === null) throw new Error("Navigation timing is unavailable.");
    const issues = [];
    if (metrics.ttfb > 800) issues.push(finding("performance_ttfb", metrics.ttfb > 1800 ? "Major" : "Minor", "Slow initial response", `TTFB was ${metrics.ttfb} ms.`, "The initial response starts within 800 ms under the current network profile.", "Profile server processing, redirects, and caching before optimizing page assets.", `PerformanceNavigationTiming.responseStart - requestStart = ${metrics.ttfb} ms`));
    if (metrics.transferredBytes > 5_000_000) issues.push(finding("performance_weight", "Minor", "Large page transfer", `The page transferred about ${(metrics.transferredBytes / 1_000_000).toFixed(1)} MB.`, "The initial page uses a smaller transfer budget.", "Inspect the largest requests and compress or defer noncritical assets.", `${metrics.resourceCount} resources; ${metrics.transferredBytes} transfer bytes`));
    if (metrics.lcp !== null && metrics.lcp > 2500) issues.push(finding("performance_lcp", metrics.lcp > 4000 ? "Major" : "Minor", "Slow largest contentful paint", `LCP was ${metrics.lcp} ms.`, "The largest visible content appears within 2.5 seconds under the current network profile.", "Optimize the largest above-the-fold element and its critical resources.", `PerformanceObserver largest-contentful-paint = ${metrics.lcp} ms`));
    if (metrics.cls !== null && metrics.cls > 0.1) issues.push(finding("performance_cls", metrics.cls > 0.25 ? "Major" : "Minor", "Layout shifts during load", `CLS was ${metrics.cls.toFixed(3)}.`, "The page remains visually stable while loading.", "Reserve dimensions for dynamic content and avoid inserting content above existing elements.", `PerformanceObserver layout-shift sum = ${metrics.cls.toFixed(3)}`));
    return issues;
  }

  if (id === "ssl_audit") {
    const requested = new URL(url);
    const actual = new URL(page.url());
    const issues = [];
    if (actual.protocol !== "https:" && !localHosts.has(actual.hostname)) issues.push(finding("ssl_insecure_transport", "Major", "Website uses unencrypted HTTP", `The page loaded over ${actual.protocol}`, "Public pages use HTTPS.", "Enable HTTPS and redirect HTTP traffic to it.", `Final page URL: ${actual.origin}`));
    const passwordForms = await page.evaluate((baseUrl) => {
      const pageUrl = new URL(baseUrl);
      const passwordFieldCount = document.querySelectorAll('input[type="password"]').length;
      const insecureActions = [...document.querySelectorAll("form")]
        .filter((form) => form.querySelector('input[type="password"]'))
        .map((form) => {
          try {
            return new URL(form.getAttribute("action") || pageUrl.href, pageUrl.href);
          } catch {
            return null;
          }
        })
        .filter((action) => action?.protocol === "http:")
        .map((action) => action.origin);
      return { passwordFieldCount, insecureActions: [...new Set(insecureActions)] };
    }, actual.href);
    if (actual.protocol === "http:" && !localHosts.has(actual.hostname) && passwordForms.passwordFieldCount) {
      issues.push(finding("ssl_password_form_http", "Critical", "Password field on an HTTP page", `${passwordForms.passwordFieldCount} password field(s) are displayed over unencrypted HTTP.`, "Password entry is served over HTTPS.", "Serve the login page over HTTPS and redirect HTTP to HTTPS before accepting credentials.", `Page origin: ${actual.origin}; password fields: ${passwordForms.passwordFieldCount}`));
    }
    if (actual.protocol === "https:" && passwordForms.insecureActions.length) {
      issues.push(finding("ssl_password_form_insecure_action", "Critical", "Password form submits to HTTP", "A password form is configured to submit to an unencrypted HTTP endpoint.", "Password forms submit only to HTTPS endpoints.", "Change the form action to HTTPS and verify the destination supports TLS.", `Insecure action origin(s): ${passwordForms.insecureActions.slice(0, 3).join(", ")}`));
    }
    const mixed = await page.evaluate(() => location.protocol === "https:" ? performance.getEntriesByType("resource").filter((entry) => entry.name.startsWith("http:")).slice(0, 5).map((entry) => entry.name) : []);
    if (mixed.length) issues.push(finding("ssl_mixed_content", /login|payment|checkout/i.test(actual.pathname) ? "Critical" : "Major", "Page requests insecure resources", `${mixed.length} HTTP resources were observed on an HTTPS page.`, "All resources load over HTTPS.", "Use HTTPS resource URLs and remove insecure redirects.", mixed.join(" | ").slice(0, 350)));
    if (requested.protocol === "http:" && actual.protocol === "https:") return issues;
    return issues;
  }

  if (id === "security_headers_audit") {
    const headers = response?.headers() || {};
    const issues = [];
    const checks = [
      ["content-security-policy", "CSP", "Major", "Set a restrictive Content-Security-Policy header."],
      ["x-content-type-options", "X-Content-Type-Options", "Minor", "Set X-Content-Type-Options: nosniff."],
      ["referrer-policy", "Referrer-Policy", "Minor", "Set an appropriate Referrer-Policy."],
    ];
    if (new URL(page.url()).protocol === "https:") checks.push(["strict-transport-security", "HSTS", "Major", "Set Strict-Transport-Security after confirming HTTPS is fully deployed."]);
    if (!headers["x-frame-options"] && !/frame-ancestors/i.test(headers["content-security-policy"] || "")) checks.push(["x-frame-options", "Frame protection", "Minor", "Set X-Frame-Options or CSP frame-ancestors."]);
    for (const [header, label, severity, recommendation] of checks) {
      if (!headers[header]) issues.push(finding(`security_header_${header.replaceAll("-", "_")}`, severity, `Missing ${label}`, `${label} was not present in the navigation response.`, `${label} protects this response.`, recommendation, `${header}: absent on ${page.url()}`));
    }
    if (headers["content-security-policy"]) {
      const directives = new Map(headers["content-security-policy"].split(";").map((entry) => entry.trim().toLowerCase().split(/\s+/)).filter((parts) => parts[0]).map(([name, ...values]) => [name, values]));
      const sources = directives.get("script-src") || directives.get("default-src") || [];
      const reasons = [];
      if (sources.includes("'unsafe-eval'")) reasons.push("unsafe-eval");
      if (sources.includes("'unsafe-inline'") && !sources.some((source) => /^'(?:nonce-|sha(?:256|384|512)-)/.test(source))) reasons.push("unsafe-inline");
      if (sources.includes("*")) reasons.push("wildcard script source");
      if (reasons.length) issues.push(finding("security_header_weak_script_policy", "Major", "Script policy permits risky execution", `The enforced Content-Security-Policy permits ${reasons.join(", ")}. This weakens protection if script injection exists; injection was not tested.`, "The enforced script policy avoids unsafe evaluation, unrestricted inline scripts, and wildcard sources.", "Remove the risky script source expressions and use scoped origins, nonces, or hashes after testing the site's scripts.", `Content-Security-Policy script directives: ${reasons.join(", ")}`));
    }
    if (new URL(page.url()).protocol === "https:" && headers["strict-transport-security"]) {
      const age = headers["strict-transport-security"].match(/(?:^|;)\s*max-age\s*=\s*"?(\d+)"?/i);
      if (!age || Number(age[1]) === 0) issues.push(finding("security_header_hsts_disabled", "Major", "HSTS is disabled or invalid", "The Strict-Transport-Security header has no positive max-age, so it does not enforce future HTTPS visits.", "HSTS declares a positive max-age on HTTPS responses.", "Set a positive max-age after confirming every relevant route works over HTTPS.", `Strict-Transport-Security max-age: ${age?.[1] || "missing/invalid"}`));
    }
    for (const cookie of (await response?.headersArray())?.filter((item) => item.name.toLowerCase() === "set-cookie") || []) {
      const name = cookie.value.split("=", 1)[0];
      const missing = ["HttpOnly", "SameSite", ...(new URL(page.url()).protocol === "https:" ? ["Secure"] : [])].filter((flag) => !new RegExp(`(?:^|;)\\s*${flag}(?:[=;]|$)`, "i").test(cookie.value));
      if (missing.length) issues.push(finding("security_header_cookie_flags", "Major", "Session cookie lacks protective flags", `Cookie ${name} lacks ${missing.join(", ")}.`, "Session cookies use appropriate HttpOnly, Secure, and SameSite attributes.", "Set protective cookie attributes on the server response.", `Set-Cookie: ${name}=[redacted]; missing ${missing.join(", ")}`));
    }
    return issues;
  }

  if (id === "security_content_audit") {
    const matches = await page.evaluate(() => {
      const html = document.documentElement.outerHTML.slice(0, 1_000_000);
      return {
        secret: /(?:api[_-]?key|client[_-]?secret|access[_-]?token)\s*[:=]\s*["'][^"']{12,}["']/i.test(html),
        stack: /(?:at\s+\S+\s+\([^)]*:\d+:\d+\)|Traceback \(most recent call last\))/i.test(document.body.innerText.slice(0, 100_000)),
        sourceMap: /sourceMappingURL\s*=/.test(html),
      };
    });
    const issues = [];
    if (matches.secret) issues.push(finding("security_content_secret", "Critical", "Possible secret exposed in HTML", "A credential-like assignment appears in rendered HTML.", "Secrets are not embedded in client-visible content.", "Remove the value, rotate the credential if real, and serve secrets only from the backend.", "Credential-like pattern matched; value redacted."));
    if (matches.stack) issues.push(finding("security_content_stack", "Minor", "Stack trace visible on page", "An exception trace appears in visible page text.", "Users do not see internal stack traces.", "Log full errors on the server and show a safe user-facing message.", "Stack trace pattern matched; details redacted."));
    if (matches.sourceMap) issues.push(finding("security_content_source_map", "Minor", "Source map reference exposed", "A sourceMappingURL reference appears in page HTML.", "Production source maps follow the site's disclosure policy.", "Confirm whether public source maps are intended and restrict them if not.", "sourceMappingURL marker found; map content not fetched."));
    return issues;
  }

  if (id === "seo_metadata_checker") {
    const metadata = await page.evaluate(() => ({
      description: document.querySelector('meta[name="description"]')?.content?.trim() || "",
      canonical: document.querySelector('link[rel="canonical"]')?.href || "",
      headings: document.querySelectorAll("h1").length,
      ogTitle: document.querySelector('meta[property="og:title"]')?.content?.trim() || "",
    }));
    const issues = [];
    if (!metadata.description) issues.push(finding("missing_meta_description", "Minor", "Missing meta description", "No description meta tag was found.", "The page has a descriptive summary for search results.", "Add a route-specific meta description.", 'meta[name="description"] absent or empty'));
    if (!metadata.canonical) issues.push(finding("missing_canonical", "Minor", "Missing canonical URL", "No canonical link was found.", "The page declares its preferred URL where appropriate.", "Add a canonical link after confirming the intended indexable URL.", 'link[rel="canonical"] absent'));
    if (metadata.headings !== 1) issues.push(finding("h1_count", "Minor", "Page heading count is unusual", `${metadata.headings} H1 headings were found.`, "The page has one clear primary heading.", "Review heading hierarchy and add one meaningful H1 if appropriate.", `document.querySelectorAll('h1').length = ${metadata.headings}`));
    if (!metadata.ogTitle) issues.push(finding("missing_og_title", "Minor", "Missing Open Graph title", "No og:title tag was found.", "Shared links have a descriptive Open Graph title.", "Add route-specific Open Graph metadata.", 'meta[property="og:title"] absent or empty'));
    return issues;
  }

  throw new Error(`Unknown passive check: ${id}`);
}
