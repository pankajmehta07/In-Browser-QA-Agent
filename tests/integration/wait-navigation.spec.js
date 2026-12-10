import { createServer } from "node:http";
import { expect, test } from "@playwright/test";

for (const opensNewTab of [false, true]) {
  test(`waits for delayed results ${opensNewTab ? "in a new tab" : "after navigation"}`, async ({ request }) => {
    const fixture = createServer((req, res) => {
      res.setHeader("Content-Type", "text/html; charset=utf-8");

      if (req.url === "/results") {
        res.end(`<!doctype html><title>Search results</title><body>
          <script>setTimeout(() => {
            const button = document.createElement('button');
            button.textContent = 'BEI-OLD';
            button.onclick = () => { location.href = '/course'; };
            document.body.append(button);
            const overlay = document.createElement('div');
            overlay.setAttribute('role', 'dialog');
            overlay.style.cssText = 'position:fixed;inset:0;background:white;z-index:10';
            overlay.textContent = 'Announcement';
            document.body.append(overlay);
            document.addEventListener('keydown', (event) => {
              if (event.key === 'Escape') overlay.remove();
            });
          }, 400)</script></body>`);
      } else if (req.url === "/course") {
        res.end(`<!doctype html><title>Course</title><body>
          <button onclick="setTimeout(() => {
            const button = document.createElement('button');
            button.textContent = 'Save';
            document.body.append(button);
          }, 400)">PDF</button></body>`);
      } else {
        res.end(`<!doctype html><title>Search</title><body>
          <label>Search subjects<input></label>
          <button onclick="${opensNewTab ? `setTimeout(() => {
            const option = document.createElement('button');
            option.setAttribute('role', 'option');
            option.textContent = 'Artificial Intelligence';
            option.onclick = () => window.open('/results', '_blank');
            document.body.append(option);
          }, 400)` : "location.href = '/results'"}">Search</button>
        </body>`);
      }
    });

    await new Promise((resolve) => fixture.listen(0, "127.0.0.1", resolve));

    try {
      const targetUrl = `http://127.0.0.1:${fixture.address().port}/`;
      const response = await request.post("/run-instruction", {
        data: {
          targetUrl,
          instruction: `Type Artificial Intelligence into Search subjects.
Click Search.
${opensNewTab ? "Wait for Artificial Intelligence.\nClick Artificial Intelligence.\n" : ""}Wait for BEI-OLD.
Press Escape.
Click BEI-OLD.
Wait for PDF.
Click on PDF.
Wait for Save.
Click Save.`,
        },
      });

      expect(response.ok()).toBeTruthy();
      const result = await response.json();
      expect(result.status, JSON.stringify({ steps: result.steps, error: result.error, rootCause: result.rootCause }, null, 2)).toBe("passed");
      expect(result.steps).toHaveLength(opensNewTab ? 11 : 9);
      expect(result.steps.every((step) => step.status === "passed")).toBeTruthy();
      expect(result.steps.find((step) => step.name === "Wait for BEI-OLD").durationMs).toBeGreaterThan(0);
      expect(result.steps.find((step) => step.name === "Press Escape")?.status).toBe("passed");
    } finally {
      await new Promise((resolve) => fixture.close(resolve));
    }
  });
}
