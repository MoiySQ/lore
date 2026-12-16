const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const {launchDesktop} = require("./desktop.cjs");

async function smoke() {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), "lore-shell-"));
  const packaged = process.argv.includes("--release");
  const release = process.env.LORE_RELEASE_DIR || process.env.STUDYMATE_RELEASE_DIR || path.resolve(__dirname, "../release");
  const executable = packaged ? path.join(release, "Lore", "Lore.exe") : process.env.LORE_TEST_SOURCE_EXE;
  const app = await launchDesktop({executable, data, source: !packaged});
  let passed = false;
  try {
    const page = app.page;
    await page.getByRole("heading", {name: "连接 AI 学习助手", exact: true}).waitFor({timeout: 90_000});
    const viewport = await page.evaluate(() => ({
      width: innerWidth, height: innerHeight, scale: devicePixelRatio,
      availableWidth: screen.availWidth, availableHeight: screen.availHeight,
    }));
    console.log("WebView2 startup viewport", viewport);
    assert.ok(viewport.width <= viewport.availableWidth && viewport.height <= viewport.availableHeight);
    assert.ok(await page.getByRole("button", {name: "暂不启用"}).evaluate(el =>
      el.getBoundingClientRect().bottom <= innerHeight));
    assert.equal(new URL(page.url()).pathname, "/");
    assert.equal(await page.evaluate(async () => (await fetch("/api/account")).status), 404);
    await app.duplicate();
    await page.getByRole("button", {name: "暂不启用"}).click();
    await page.getByRole("heading", {name: "首页", exact: true}).waitFor();
    await page.getByRole("link", {name: "打开课程库"}).click();
    await page.waitForURL("**/courses");
    passed = true;
  } finally {
    await app.close();
    if (passed) {
      const resolved = fs.realpathSync(data);
      assert.equal(path.dirname(resolved), fs.realpathSync(os.tmpdir()));
      assert.match(path.basename(resolved), /^lore-shell-/);
      fs.rmSync(resolved, {recursive: true, force: true, maxRetries: 8, retryDelay: 250});
    }
  }
  console.log("Tauri window, onboarding, course library, single instance and service shutdown passed.");
}

smoke().catch(error => {console.error(error); process.exitCode = 1;});
