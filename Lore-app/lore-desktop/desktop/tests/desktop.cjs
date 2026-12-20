const assert = require("node:assert/strict");
const {spawn, spawnSync} = require("node:child_process");
const fs = require("node:fs");
const {createServer} = require("node:net");
const path = require("node:path");
const {setTimeout: delay} = require("node:timers/promises");
const {chromium} = require("../../frontend/node_modules/playwright");
const {prepareSource, root} = require("../build.cjs");

const origin = "http://127.0.0.1:18412";
const servicePorts = [18412];

async function portResponds(port) {
  try {
    await fetch(`http://127.0.0.1:${port}/`, {signal: AbortSignal.timeout(350)});
    return true;
  } catch (error) {
    return error.cause?.code !== "ECONNREFUSED";
  }
}

async function waitFor(check, message, milliseconds = 30_000) {
  const deadline = Date.now() + milliseconds;
  while (Date.now() < deadline) {
    const result = await check();
    if (result) return result;
    await delay(90);
  }
  throw Error(message);
}

async function freePort() {
  const socket = createServer();
  return new Promise((resolve, reject) => {
    socket.once("error", reject);
    socket.listen(0, "127.0.0.1", () => {
      const {port} = socket.address();
      socket.close(error => error ? reject(error) : resolve(port));
    });
  });
}

async function checkPortsClosed() {
  await waitFor(async () => !(await Promise.all(servicePorts.map(portResponds))).some(Boolean),
    "Lore left a local service listening after exit.", 8000);
}

function windowCommand(pid, command) {
  const result = spawnSync("powershell.exe", ["-NoProfile", "-NonInteractive", "-Command",
    `$process = Get-Process -Id ${pid} -ErrorAction SilentlyContinue; if ($process) { ${command} }`],
  {windowsHide: true, encoding: "utf8", timeout: 8000});
  if (result.error || result.status !== 0) throw result.error || Error(result.stderr || "Window automation failed.");
  return result.stdout.trim();
}

async function launchDesktop({executable, data, source = false}) {
  for (const port of servicePorts) assert.equal(await portResponds(port), false, `Port ${port} is already in use.`);
  executable ??= prepareSource();
  const debuggingPort = await freePort();
  const env = {
    ...process.env,
    LORE_SOURCE_ROOT: source ? root : "",
    LORE_DATA_DIR: data,
    LORE_CONFIG: path.join(data, "config.yaml"),
    LORE_E2E_FIXTURE: "1",
    WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: `--remote-debugging-port=${debuggingPort}`,
  };
  if (!source) env.PATH = path.join(process.env.SystemRoot, "System32");
  const cwd = source ? root : path.dirname(executable);
  const app = spawn(executable, [], {cwd, env, stdio: "ignore"});
  let launchError;
  app.once("error", error => { launchError = error; });
  let browser;
  const stopped = new Promise(resolve => app.once("exit", resolve));

  async function close({crash = false} = {}) {
    await browser?.close().catch(() => {});
    if (app.exitCode === null && app.signalCode === null && app.pid) {
      if (crash) app.kill();
      else windowCommand(app.pid, "[void]$process.CloseMainWindow()");
      try {
        await waitFor(() => app.exitCode !== null || app.signalCode !== null, "Lore did not close normally.", 7000);
      } finally {
        if (app.exitCode === null && app.signalCode === null) app.kill();
        await stopped;
        await checkPortsClosed();
      }
    } else {
      await checkPortsClosed();
    }
  }

  try {
    const endpoint = await waitFor(async () => {
      if (launchError) throw launchError;
      if (app.exitCode !== null) throw Error(`Lore exited (${app.exitCode}) before opening its window.`);
      const version = await fetch(`http://127.0.0.1:${debuggingPort}/json/version`,
        {signal: AbortSignal.timeout(500)}).then(response => response.json()).catch(() => null);
      return version?.webSocketDebuggerUrl;
    }, "WebView2 did not start.", 45_000);
    browser = await chromium.connectOverCDP(endpoint);
    const page = await waitFor(async () => browser.contexts().flatMap(context => context.pages())
      .find(target => target.url().startsWith(origin + "/")), "Lore did not navigate to its local UI.", 70_000);
    assert.equal((await fetch(origin + "/api/health")).status, 403, "Direct unauthenticated access must stay blocked.");
    assert.equal((await fetch(origin + "/courses")).status, 403, "The UI requires the desktop token too.");
    return {
      page,
      close,
      async duplicate() {
        const duplicate = spawn(executable, [], {cwd, env, stdio: "ignore"});
        duplicate.once("error", error => { launchError = error; });
        try {
          await waitFor(() => {
            if (launchError) throw launchError;
            return duplicate.exitCode !== null;
          }, "Second instance did not hand off to the first instance.", 6500);
        } finally {
          if (duplicate.exitCode === null) duplicate.kill();
        }
      },
    };
  } catch (error) {
    const log = path.join(data, "desktop-startup.log");
    if (fs.existsSync(log)) console.error(fs.readFileSync(log, "utf8"));
    await close({crash: true});
    throw error;
  }
}

module.exports = {launchDesktop};
