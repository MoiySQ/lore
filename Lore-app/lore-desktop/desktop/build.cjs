const {spawnSync} = require("node:child_process");
const {createHash} = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "..");
const frontend = path.join(root, "frontend");
const dist = ".next-desktop";
const apiOrigin = "http://127.0.0.1:18411";

function setting(name) {
  return process.env[`LORE_${name}`] || process.env[`STUDYMATE_${name}`];
}

function run(binary, args, cwd, options = {}) {
  const result = spawnSync(binary, args, {cwd, windowsHide: true, stdio: "inherit", ...options});
  if (result.error?.code === "ENOENT" && binary === "cargo") {
    throw Error("找不到 cargo。请安装 Rust MSVC 工具链，或设置 LORE_CARGO。", {cause: result.error});
  }
  if (result.error) throw result.error;
  if (result.status !== 0) throw Error(`${path.basename(binary)} 退出（${result.status}）`);
  return result.stdout?.trim();
}

function buildShell() {
  if (process.platform !== "win32") throw Error("Lore 桌面版需要在 Windows 上构建。");
  const src = path.join(__dirname, "src-tauri");
  const target = path.resolve(process.env.CARGO_TARGET_DIR || path.join(src, "target"));
  run(setting("CARGO") || "cargo", [
    "build", "--release", "--locked", "--manifest-path", path.join(src, "Cargo.toml"), "--target-dir", target,
  ], src);
  const executable = path.join(target, "release", "Lore.exe");
  if (!fs.existsSync(executable)) throw Error("找不到 Tauri 应用构建产物。");
  return executable;
}

function frontendFingerprint() {
  const hash = createHash("sha256");
  function add(relative) {
    const fullPath = path.join(frontend, relative);
    hash.update(relative + "\0");
    if (!fs.existsSync(fullPath)) return;
    const stat = fs.statSync(fullPath);
    if (stat.isFile()) {
      hash.update(fs.readFileSync(fullPath)).update("\0");
      return;
    }
    for (const entry of fs.readdirSync(fullPath, {withFileTypes: true}).sort((a, b) => a.name.localeCompare(b.name))) {
      if (entry.isDirectory() || entry.isFile()) add(path.join(relative, entry.name));
    }
  }
  for (const entry of ["app", "components", "features", "lib", "public", "ui", "package.json", "package-lock.json",
    "next.config.js", "tsconfig.json", "postcss.config.js", "postcss.config.mjs", "tailwind.config.ts", "proxy.ts", "middleware.ts"]) add(entry);
  return hash.digest("hex");
}

function buildFrontend(output, release = false) {
  const next = path.join(frontend, "node_modules", "next", "dist", "bin", "next");
  if (!fs.existsSync(next)) throw Error("前端依赖未安装。请在 frontend 运行 npm ci。");
  run(process.execPath, [next, "build"], frontend, {
    env: {...process.env, STUDYMATE_STANDALONE: release ? "1" : "0", STUDYMATE_NEXT_DIST: output,
      BACKEND_PORT: "18411", BACKEND_ORIGIN: apiOrigin, NEXT_TELEMETRY_DISABLED: "1"},
  });
}

function prepareSource() {
  const executable = buildShell();
  const marker = path.join(frontend, dist, "studymate-source.sha256");
  const fingerprint = frontendFingerprint();
  if (!fs.existsSync(path.join(frontend, dist, "BUILD_ID")) ||
    !fs.existsSync(marker) || fs.readFileSync(marker, "utf8") !== fingerprint) {
    buildFrontend(dist);
    fs.writeFileSync(marker, fingerprint, "utf8");
  }
  return executable;
}

module.exports = {buildShell, buildFrontend, prepareSource, root, run, setting};
