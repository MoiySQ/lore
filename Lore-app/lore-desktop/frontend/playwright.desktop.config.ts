import { defineConfig } from "@playwright/test";
import os from "node:os";
import path from "node:path";

// Each run owns an isolated directory. Never read or reset the user's workspace.
process.env.STUDYMATE_DESKTOP_E2E_DATA ??= path.join(os.tmpdir(), `studymate-desktop-e2e-${process.pid}-${Date.now()}`);
const data = process.env.STUDYMATE_DESKTOP_E2E_DATA;
const apiPort = process.env.STUDYMATE_TEST_API_PORT ?? "8291";
const uiPort = process.env.STUDYMATE_TEST_UI_PORT ?? "3811";

export default defineConfig({
  testDir: "./tests/desktop",
  workers: 1,
  timeout: 60_000,
  expect: {timeout: 15_000},
  reporter: "list",
  use: {baseURL: `http://127.0.0.1:${uiPort}`, trace: "retain-on-failure",
    ...(process.env.STUDYMATE_TEST_EDGE ? {channel: "msedge"} : {})},
  webServer: [
    {
      command: `${process.platform === "win32" ? ".venv\\Scripts\\python.exe" : ".venv/bin/python"} -m uvicorn app.desktop_app:app --host 127.0.0.1 --port ${apiPort}`,
      cwd: "../backend",
      env: {STUDYMATE_DATA_DIR: data, STUDYMATE_CONFIG: path.join(data, "config.yaml"), STUDYMATE_E2E_FIXTURE: "1", PYTHONUTF8: "1"},
      url: `http://127.0.0.1:${apiPort}/api/health`,
      reuseExistingServer: false,
    },
    {
      command: `node node_modules/next/dist/bin/next dev -H 127.0.0.1 -p ${uiPort}`,
      env: {BACKEND_PORT: apiPort, STUDYMATE_NEXT_DIST: ".next-desktop-e2e", NEXT_TELEMETRY_DISABLED: "1"},
      url: `http://127.0.0.1:${uiPort}`,
      reuseExistingServer: false,
    },
  ],
});
