import { defineConfig, devices } from "@playwright/test";

/**
 * Single sign-on and provisioning in a real browser, against real identity servers (ADR-0135).
 * Run it with `uv run hv identity-e2e`: that starts the servers, an API and a database of its own
 * in throwaway containers, and passes on where they are. HV_IDENTITY_BUILD=false serves the web
 * app's last build.
 */
const PORT = 3100;
const API = process.env.HV_API_INTERNAL_URL;
if (!API || !process.env.HV_IDENTITY_VALKEY_CONTAINER) {
  throw new Error("Run this suite with `uv run hv identity-e2e`.");
}
const build = process.env.HV_IDENTITY_BUILD === "false" ? "" : "next build && ";

export default defineConfig({
  testDir: "./e2e/identity",
  // One at a time: they share one organisation's connection, and the provider's keys and clock.
  workers: 1,
  fullyParallel: false,
  forbidOnly: true,
  retries: 0,
  reporter: [["list"]],
  // Real servers on a busy PC; one test waits a minute for a sign-in to run out.
  timeout: 150_000,
  expect: { timeout: 20_000 },
  use: {
    baseURL: `http://app.hirevion.localhost:${PORT}`,
    trace: "retain-on-failure",
    launchOptions: {
      args: ["--host-resolver-rules=MAP *.hirevion.localhost 127.0.0.1"],
    },
    ...devices["Desktop Chrome"],
  },
  projects: [
    { name: "sign-in", testIgnore: "provisioning.spec.ts" },
    { name: "provisioning", testMatch: "provisioning.spec.ts" },
  ],
  webServer: [
    {
      command: `${build}next start -H 127.0.0.1 -p ${PORT + 1}`,
      url: `http://127.0.0.1:${PORT + 1}/login`,
      env: { HV_WEB_DEV_TOOLS: "false", HV_API_INTERNAL_URL: API },
      reuseExistingServer: false,
      timeout: 480_000,
    },
    {
      command: "node e2e/auth/gateway.mjs",
      url: `http://127.0.0.1:${PORT}/login`,
      env: {
        HV_API_INTERNAL_URL: API,
        HV_GATEWAY_PORT: String(PORT),
        HV_WEB_PORT: String(PORT + 1),
      },
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
