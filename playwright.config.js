import { defineConfig } from "@playwright/test";

const isCi = process.env.CI === "true";
const apiPort = Number(process.env.QA_TEST_API_PORT || 4000);
const dashboardPort = Number(process.env.QA_TEST_DASHBOARD_PORT || 5174);
const isolated = Boolean(process.env.QA_TEST_API_PORT || process.env.QA_TEST_DASHBOARD_PORT);

export default defineConfig({
  testDir: "./tests/integration",
  fullyParallel: false,
  workers: 1,
  timeout: 60_000,
  expect: {
    timeout: 5_000,
  },
  retries: isCi ? 1 : 0,
  reporter: [
    [isCi ? "line" : "list"],
    ["html", { open: "never", outputFolder: "playwright-report" }],
  ],
  use: {
    baseURL: `http://127.0.0.1:${apiPort}`,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  webServer: [
    {
      command: "npm run dev:target",
      url: "http://127.0.0.1:5173",
      reuseExistingServer: !isCi,
      timeout: 120_000,
    },
    {
      command: `npm run dev -w apps/dashboard -- --port ${dashboardPort} --strictPort`,
      url: `http://127.0.0.1:${dashboardPort}`,
      reuseExistingServer: !isCi && !isolated,
      timeout: 120_000,
      env: { ...process.env, VITE_API_URL: `http://127.0.0.1:${apiPort}` },
    },
    {
      command: `python -m uvicorn backend.app:app --host 127.0.0.1 --port ${apiPort}`,
      url: `http://127.0.0.1:${apiPort}/health`,
      reuseExistingServer: !isCi && !isolated,
      timeout: 120_000,
      env: {
        ...process.env,
        QA_HEADLESS: "true",
        QA_SLOW_MO: "0",
      },
    },
  ],
});
