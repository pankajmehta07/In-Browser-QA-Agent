// Keep UI fixtures offline, including third-party CSS font imports.
export async function blockForeignRequests(page, origin) {
  await page.route("**/*", route => new URL(route.request().url()).origin === origin
    ? route.fallback() : route.abort("blockedbyclient"));
}
