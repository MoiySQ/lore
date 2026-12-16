const { spawn } = require("node:child_process");
const { closeSync, existsSync, mkdirSync, openSync, readFileSync, readdirSync, writeFileSync } = require("node:fs");
const { createHash } = require("node:crypto");
const path = require("node:path");
const { setTimeout: delay } = require("node:timers/promises");

const UI_PORT = 18412;
const API_PORT = 18411;
const origin = "http://127.0.0.1:" + UI_PORT;
const header = "x-studymate-desktop";
const dist = ".next-desktop";

function frontendFingerprint(frontend) {
  const hash = createHash("sha256");
  function add(relative) {
    const fullPath = path.join(frontend, relative);
    hash.update(relative + "\0");
    if (!existsSync(fullPath)) return;
    const entries = readdirSync(fullPath, {withFileTypes: true}).sort((a, b) => a.name.localeCompare(b.name));
    for (const entry of entries) {
      const child = path.join(relative, entry.name);
      if (entry.isDirectory()) add(child);
      else if (entry.isFile()) hash.update(child + "\0").update(readFileSync(path.join(frontend, child))).update("\0");
    }
  }
  for (const folder of ["app", "components", "features", "lib", "public", "ui"]) add(folder);
  for (const file of ["package.json", "package-lock.json", "next.config.js", "tsconfig.json",
    "postcss.config.js", "postcss.config.mjs", "tailwind.config.ts", "proxy.ts", "middleware.ts"]) {
    if (existsSync(path.join(frontend, file))) {
      hash.update(file + "\0").update(readFileSync(path.join(frontend, file))).update("\0");
    }
  }
  return hash.digest("hex");
}

function desktopRuntime(root, token, {data, resources} = {}) {
  const children = new Set();
  data ??= process.env.STUDYMATE_DATA_DIR || path.join(root, "data");
  const log = path.join(data, "desktop-startup.log");
  const next = path.join(root, "frontend", "node_modules", "next", "dist", "bin", "next");
  const env = {...process.env, BACKEND_PORT: String(API_PORT), BACKEND_ORIGIN: "http://127.0.0.1:" + API_PORT,
    STUDYMATE_ORIGIN: origin, STUDYMATE_NEXT_DIST: dist, STUDYMATE_DESKTOP_TOKEN: token,
    NEXT_TELEMETRY_DISABLED: "1", PYTHONUTF8: "1", STUDYMATE_DATA_DIR: data};
  if (resources) {
    env.STUDYMATE_NODE_EXE = path.join(resources, "node", "node.exe");
    env.PYTHONHOME = path.join(resources, "python");
    env.PYTHONNOUSERSITE = "1";
    env.PYTHONDONTWRITEBYTECODE = "1";
    env.HOSTNAME = "127.0.0.1";
    env.PORT = String(UI_PORT);
    delete env.PYTHONPATH;
  }
  let startup;
  let stopping = false;
  let failure;

  function launch(binary, args, folder, build = false) {
    const output = openSync(log, "a");
    let child;
    try {
      child = spawn(binary, args, {
        cwd: path.join(root, folder), env: binary === process.execPath ? {...env, ELECTRON_RUN_AS_NODE: "1"} : env,
        stdio: ["ignore", output, output], windowsHide: true,
      });
    } finally {
      closeSync(output);
    }
    children.add(child);
    return new Promise((resolve, reject) => {
      child.once("error", error => {
        children.delete(child);
        failure = error;
        if (build) reject(error);
      });
      child.once("exit", code => {
        children.delete(child);
        if (build && code === 0) resolve();
        else if (!stopping) {
          failure = Error(`${folder} 进程提前退出（${code}）。`);
          if (build) reject(failure);
        } else if (build) reject(Error("桌面应用已关闭。"));
      });
      if (!build) resolve();
    });
  }

  async function start() {
    mkdirSync(data, {recursive: true});
    const python = resources ? path.join(resources, "python", "python.exe")
      : path.join(root, "backend", ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
    const frontend = path.join(root, "frontend");
    const server = path.join(frontend, "server.js");
    const required = resources
      ? [python, env.STUDYMATE_NODE_EXE, server, path.join(root, "backend", "app", "desktop_app.py"),
         path.join(root, "engine-node", "vendor", "studymate", "package.json"),
         path.join(resources, "preset", "skills", "local-qa", "SKILL.md"),
         path.join(resources, "templates", "MEMORY.md")]
      : [python, next];
    const missing = required.filter(file => !existsSync(file));
    if (missing.length) {
      throw Error("缺少运行文件，请重新复制完整发布目录或按工程说明安装依赖。\n" + missing.join("\n"));
    }
    if (!resources) {
      const marker = path.join(frontend, dist, "studymate-source.sha256");
      const fingerprint = frontendFingerprint(frontend);
      if (!existsSync(path.join(frontend, dist, "BUILD_ID")) ||
          !existsSync(marker) || readFileSync(marker, "utf8") !== fingerprint) {
        await launch(process.execPath, [next, "build"], "frontend", true);
        writeFileSync(marker, fingerprint, "utf8");
      }
    }
    await launch(python, ["-m", "uvicorn", "app.desktop_app:app", "--host", "127.0.0.1", "--port", String(API_PORT)], "backend");
    if (resources) await launch(env.STUDYMATE_NODE_EXE, [server], "frontend");
    else await launch(process.execPath, [next, "start", "-H", "127.0.0.1", "-p", String(UI_PORT)], "frontend");
    for (let attempt = 0; attempt < 75; attempt++) {
      if (stopping) throw Error("桌面应用已关闭。");
      if (failure) throw failure;
      const result = await fetch(origin + "/api/health", {headers: {[header]: token},
        redirect: "error", signal: AbortSignal.timeout(800)}).catch(() => null);
      if (result?.ok && (await result.json().catch(() => null))?.shared === true) return;
      await delay(400);
    }
    throw Error("本机桌面服务启动超时。");
  }

  function stop() {
    stopping = true;
    for (const child of children) child.kill();
  }

  return {
    log,
    async hasActiveJob() {
      const result = await fetch(origin + "/api/course-jobs", {headers: {[header]: token},
        redirect: "error", signal: AbortSignal.timeout(1500)});
      return result.ok && ["queued", "running", "cancelling"].includes((await result.json())?.status);
    },
    start() {
      if (!startup) {
        stopping = false;
        failure = null;
        startup = start().catch(error => {
          stop();
          startup = null;
          throw error;
        });
      }
      return startup;
    },
    stop,
  };
}

module.exports = {desktopRuntime, origin, header, API_PORT, UI_PORT};
