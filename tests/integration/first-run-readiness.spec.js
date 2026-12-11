import { createServer } from "node:http";
import { expect, test } from "@playwright/test";

for (const instruction of [
  "Go to Login.\nType user@example.com into Email.\nClick Login.\nCheck that Dashboard is visible.",
  "Click Login.\nCheck that Dashboard is visible.",
]) {
  test(`waits for a delayed first-render target: ${instruction.split(".")[0]}`, async ({ request }) => {
    const fixture = createServer((req, res) => {
      res.setHeader("Content-Type", "text/html; charset=utf-8");
      res.end(`<!doctype html><title>Delayed login</title><body>
        <script>
          window.addEventListener('load', () => setTimeout(() => {
            document.body.innerHTML = '<h1>Login</h1><label>Email<input></label><button>Login</button>';
            document.querySelector('button').onclick = () => {
              document.body.innerHTML = '<h1>Dashboard</h1>';
            };
          }, 1200));
        </script></body>`);
    });
    await new Promise((resolve) => fixture.listen(0, "127.0.0.1", resolve));

    try {
      const response = await request.post("/run-instruction", {
        data: { instruction, targetUrl: `http://127.0.0.1:${fixture.address().port}/` },
      });
      const result = await response.json();
      expect(response.ok(), JSON.stringify(result)).toBeTruthy();
      expect(result.status, result.errorMessage).toBe("passed");
      expect(result.steps.every((step) => step.status === "passed")).toBeTruthy();
    } finally {
      await new Promise((resolve) => fixture.close(resolve));
    }
  });
}
