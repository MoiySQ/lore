import { defineConfig } from "@playwright/test";
import os from "node:os";
import path from "node:path";

// Each run owns an isolated directory. Never read or reset the user's workspace.
process.env.LORE_DESKTOP_E2E_DATA ??= path.join(os.tmpdir(), `lore-desktop-e2e-${process.pid}-${Date.now()}`);
const data = process.env.LORE_DESKTOP_E2E_DATA;
const apiPort = process.env.LORE_TEST_API_PORT ?? "8291";
const uiPort = process.env.LORE_TEST_UI_PORT ?? "3811";
const useExport = process.env.LORE_TEST_STATIC === "1";
const serverPort = useExport ? uiPort : apiPort;
const channel = process.env.LORE_TEST_BROWSER ?? (process.env.LORE_TEST_EDGE ? "msedge" : undefined);

export default defineConfig({
  testDir: "./tests/desktop",
  workers: 1,
  timeout: 60_000,
  expect: {timeout: 15_000},
  reporter: "list",
  outputDir: "test-results-desktop",
  use: {baseURL: `http://127.0.0.1:${uiPort}`, trace: "retain-on-failure", channel},
  webServer: [
    {
      command: `${useExport ? "node ../desktop/build.cjs && " : ""}${process.platform === "win32" ? ".venv\\Scripts\\python.exe" : ".venv/bin/python"} -m uvicorn app.desktop_app:app --host 127.0.0.1 --port ${serverPort}`,
      timeout: useExport ? 180_000 : 60_000,
      cwd: "../backend",
      env: {LORE_DATA_DIR: data, LORE_CONFIG: path.join(data, "config.yaml"), LORE_E2E_FIXTURE: "1", PYTHONUTF8: "1",
        LORE_STATIC_DIR: useExport ? path.resolve(".next-desktop-static") : ""},
      url: `http://127.0.0.1:${serverPort}/api/health`,
      reuseExistingServer: false,
    },
    ...useExport ? [] : [{
      command: `node node_modules/next/dist/bin/next dev -H 127.0.0.1 -p ${uiPort}`,
      env: {BACKEND_PORT: apiPort, LORE_NEXT_DIST: ".next-desktop-e2e", NEXT_TELEMETRY_DISABLED: "1"},
      url: `http://127.0.0.1:${uiPort}`,
      reuseExistingServer: false,
    }],
  ],
});
