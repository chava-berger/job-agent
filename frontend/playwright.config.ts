import { defineConfig, devices } from "@playwright/test";

// End-to-end checks of the main screens against a real backend on a throwaway SQLite database.
// Run: npm run e2e  (first time: npx playwright install chromium)
// PYTHON: the Python that has the backend's requirements (default "python").
// CHROMIUM_PATH: use an existing Chromium instead of Playwright's own download.
const python = process.env.PYTHON ?? "python";
const dbDir = process.env.E2E_DATA_DIR ?? "/tmp/job-agent-e2e";
const launchOptions = process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {};

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? "github" : "list",
  use: { baseURL: "http://127.0.0.1:3100", trace: "off", launchOptions },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], launchOptions } },
    { name: "mobile", use: { ...devices["Pixel 7"], launchOptions } },
  ],
  webServer: [
    {
      command: `rm -rf ${dbDir} && mkdir -p ${dbDir} && cd ../backend && ${python} -m uvicorn app.main:app --port 8100`,
      url: "http://127.0.0.1:8100/api/health",
      env: { DATABASE_URL: `sqlite:///${dbDir}/e2e.db`, DATA_DIR: dbDir, SCHEDULER_ENABLED: "false",
             DISCOVERY_ENABLED: "false", ANTHROPIC_API_KEY: "", GEMINI_API_KEY: "", API_TOKEN: "" },
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      // a production build: what users run, and no first-visit compile delays
      command: "npx next build && npx next start -p 3100",
      url: "http://127.0.0.1:3100",
      env: { BACKEND_URL: "http://127.0.0.1:8100", NEXT_DIST_DIR: ".next-e2e", APP_PASSWORD: "", API_TOKEN: "" },
      reuseExistingServer: false,
      timeout: 240_000,
    },
  ],
});
