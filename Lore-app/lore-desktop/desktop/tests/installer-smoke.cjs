const assert = require("node:assert/strict");
const {spawnSync} = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const {setTimeout: delay} = require("node:timers/promises");
const version = require("../check-version.cjs");

if (process.platform !== "win32") throw Error("The installer smoke test requires Windows.");

const uninstallKey = "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Lore.Desktop_is1";
const registry = spawnSync("reg.exe", ["query", uninstallKey, "/reg:64"], {windowsHide: true});
if (registry.error) throw registry.error;
assert.notEqual(registry.status, 0, "Run installer smoke under a Windows user without a registered Lore installation.");

const release = process.env.LORE_RELEASE_DIR || path.resolve(__dirname, "../release");
const scratch = fs.mkdtempSync(path.join(os.tmpdir(), "lore-installer-test-"));
const installed = path.join(scratch, "离线 Lore");
const uninstall = path.join(installed, "unins000.exe");
let succeeded = false;
let uninstalling = false;

function run(binary, args, options = {}) {
  const result = spawnSync(binary, args, {stdio: "inherit", windowsHide: true, timeout: 180_000, ...options});
  if (result.error) throw result.error;
  assert.equal(result.status, 0, `${path.basename(binary)} did not complete successfully.`);
}

async function removeInstallation() {
  uninstalling = true;
  run(uninstall, ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOCLOSEAPPLICATIONS"]);
  const deadline = Date.now() + 30_000;
  while (fs.existsSync(uninstall) && Date.now() < deadline) await delay(250);
  assert.ok(!fs.existsSync(uninstall), "The uninstaller did not finish its cleanup.");
}

async function smoke() {
  try {
    const installer = path.join(release, "Lore-Setup.exe");
    // Exercise upgrade cleanup in our temporary installation, never in a real profile.
    const obsolete = ["node", "lore/frontend", "python"].map(dir =>
      path.join(installed, "resources", dir, "old-runtime.txt"));
    for (const file of obsolete) {
      fs.mkdirSync(path.dirname(file), {recursive: true});
      fs.writeFileSync(file, "obsolete");
    }
    fs.writeFileSync(path.join(installed, "resources/lore-tauri.json"), JSON.stringify({layout: 2}));
    run(installer, [
      "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOCLOSEAPPLICATIONS", "/NOICONS",
      "/LANG=zhcn", `/DIR=${installed}`, `/LOG=${path.join(scratch, "setup.log")}`,
    ]);
    assert.ok(fs.existsSync(path.join(installed, "Lore.exe")));
    assert.ok(fs.existsSync(uninstall));
    for (const file of obsolete) assert.ok(!fs.existsSync(file), `Stale runtime file: ${file}`);
    assert.equal(JSON.parse(fs.readFileSync(path.join(installed, "resources/lore-tauri.json"), "utf8")).layout, 3);
    for (const file of [installer, path.join(installed, "Lore.exe")]) {
      const result = spawnSync("powershell.exe", ["-NoProfile", "-NonInteractive", "-Command",
        "(Get-Item -LiteralPath $env:LORE_VERSION_FILE).VersionInfo.ProductVersion"], {
        env: {...process.env, LORE_VERSION_FILE: file}, windowsHide: true, encoding: "utf8", timeout: 15_000,
      });
      if (result.error) throw result.error;
      assert.equal(result.status, 0, result.stderr);
      assert.equal(result.stdout.trim(), version, file);
    }
    run(process.execPath, [path.join(__dirname, "packaged-smoke.cjs")], {
      env: {...process.env, LORE_TEST_INSTALL_DIR: installed},
    });
    await removeInstallation();
    assert.ok(!fs.existsSync(path.join(installed, "Lore.exe")));
    succeeded = true;
    console.log("Windows installer, installed runtime, and uninstaller passed.");
  } catch (error) {
    const log = path.join(scratch, "setup.log");
    if (fs.existsSync(log)) console.error(`Installer log: ${log}`);
    throw error;
  } finally {
    if (!uninstalling && fs.existsSync(uninstall)) await removeInstallation();
    if (succeeded) fs.rmSync(scratch, {recursive: true, force: true, maxRetries: 3});
  }
}

smoke().catch(error => {console.error(error); process.exitCode = 1;});
