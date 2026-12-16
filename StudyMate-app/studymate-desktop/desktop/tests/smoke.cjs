const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { _electron } = require("../../frontend/node_modules/playwright");

async function smoke() {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), "studymate-shell-"));
  const desktop = path.resolve(__dirname, "..");
  const packaged = process.argv.includes("--release");
  const release = process.env.STUDYMATE_RELEASE_DIR ?? path.join(desktop, "release");
  const executable = packaged ? path.join(release, "StudyMate", "StudyMate.exe") : require("electron");
  const app = await _electron.launch({
    args: packaged ? [] : [desktop],
    executablePath: executable,
    env: {
      ...process.env,
      STUDYMATE_DATA_DIR: data,
      STUDYMATE_CONFIG: path.join(data, "config.yaml"),
      STUDYMATE_E2E_FIXTURE: "1",
    },
  });
  try {
    const page = await app.firstWindow();
    await page.getByRole("heading", {name: "连接 AI 学习助手", exact: true}).waitFor({timeout: 90_000});
    assert.equal(new URL(page.url()).pathname, "/");
    assert.equal(await page.evaluate(async () => (await fetch("/api/account")).status), 404);
    await page.getByRole("button", {name: "暂不启用"}).click();
    await page.getByRole("heading", {name: "首页", exact: true}).waitFor();
    await page.getByRole("link", {name: /样课/}).first().click();
    await page.waitForURL("**/sample");
  } catch (error) {
    const log = path.join(data, "desktop-startup.log");
    if (fs.existsSync(log)) console.error(fs.readFileSync(log, "utf8"));
    throw error;
  } finally {
    const terminate = setTimeout(() => app.process().kill(), 5000);
    try {
      await app.close();
    } finally {
      clearTimeout(terminate);
    }
  }
}

smoke().then(
  () => console.log("Windows Electron smoke passed."),
  error => { console.error(error); process.exitCode = 1; },
);
