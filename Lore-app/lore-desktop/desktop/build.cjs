const {spawnSync} = require("node:child_process");
const {createHash} = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "..");
const frontend = path.join(root, "frontend");
const dist = ".next-desktop-static";

function setting(name) {
  return process.env[`LORE_${name}`];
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
  hash.update(fs.readFileSync(__filename));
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
    "next.config.js", "tsconfig.json", "postcss.config.js", "postcss.config.mjs", "tailwind.config.ts"]) add(entry);
  return hash.digest("hex");
}

// On Windows Next may export segment separators as subdirectories. Its router
// requests the same segments joined with dots on every platform.
function normalizeSegments(directory) {
  for (const relative of fs.readdirSync(directory, {recursive: true})) {
    const parts = relative.split(path.sep);
    const first = parts.findIndex(part => part.startsWith("__next."));
    if (first < 0 || first === parts.length - 1 || !relative.endsWith(".txt")) continue;
    const target = path.join(directory, ...parts.slice(0, first), parts.slice(first).join("."));
    if (fs.existsSync(target)) throw Error(`静态路由文件重名：${relative}`);
    fs.renameSync(path.join(directory, relative), target);
  }
}

function buildFrontend() {
  const next = path.join(frontend, "node_modules", "next", "dist", "bin", "next");
  if (!fs.existsSync(next)) throw Error("前端依赖未安装。请在 frontend 运行 npm ci。");
  run(process.execPath, [next, "build"], frontend, {
    env: {...process.env, LORE_STATIC_UI: "1", LORE_NEXT_DIST: dist, NEXT_TELEMETRY_DISABLED: "1"},
  });
  const directory = path.join(frontend, dist);
  normalizeSegments(directory);
  for (const file of ["index.html", "chat.html", "courses.html", "generate.html", "_next/static",
    "courses/__next.courses.__PAGE__.txt", "settings/providers/__next.settings.providers.__PAGE__.txt"]) {
    if (!fs.existsSync(path.join(directory, file))) throw Error(`静态界面缺少 ${file}`);
  }
  fs.writeFileSync(path.join(frontend, `${dist}.sha256`), frontendFingerprint(), "utf8");
  return directory;
}

function ensureFrontend() {
  const marker = path.join(frontend, `${dist}.sha256`);
  const fingerprint = frontendFingerprint();
  if (!fs.existsSync(path.join(frontend, dist, "index.html")) ||
    !fs.existsSync(marker) || fs.readFileSync(marker, "utf8") !== fingerprint) {
    buildFrontend();
  }
}

function prepareSource() {
  const executable = buildShell();
  ensureFrontend();
  return executable;
}

if (require.main === module) ensureFrontend();

module.exports = {buildShell, buildFrontend, prepareSource, root, run, setting};
