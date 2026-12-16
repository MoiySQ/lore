const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { spawnSync } = require("node:child_process");
const { API_PORT } = require("./runtime.cjs");

if (process.platform !== "win32") throw Error("请在 Windows 上构建发行版");
const root = path.resolve(__dirname, "..");
const project = path.dirname(root);
const frontend = path.join(root, "frontend");
const backend = path.join(root, "backend");
const engine = path.join(root, "engine-node");
const electron = path.dirname(require("electron"));
const python = path.join(backend, ".venv", "Scripts", "python.exe");
const dist = ".next-desktop-release";
const release = process.env.STUDYMATE_RELEASE_DIR ? path.resolve(process.env.STUDYMATE_RELEASE_DIR) : path.join(__dirname, "release");
const output = path.join(release, "StudyMate");
const installer = path.join(release, "StudyMate-Setup.exe");
const portableOnly = process.argv.includes("--portable");
const architecture = {x64: "x64compatible", arm64: "arm64"}[process.arch];
if (!architecture) throw Error("当前打包支持 x64 和 ARM64 Windows。");

function findCompiler() {
  const configured = process.env.STUDYMATE_ISCC;
  const roots = [process.env["ProgramFiles(x86)"], process.env.ProgramFiles, process.env.LOCALAPPDATA].filter(Boolean);
  const candidates = configured ? [path.resolve(configured)] : roots.flatMap(root => [
    path.join(root, "Inno Setup 6", "ISCC.exe"),
    path.join(root, "Programs", "Inno Setup 6", "ISCC.exe"),
  ]);
  const found = candidates.find(file => fs.existsSync(file));
  if (!found) throw Error("找不到 Inno Setup 6 编译器。请安装 Inno Setup，或设置 STUDYMATE_ISCC 指向 ISCC.exe。");
  return found;
}

const compiler = portableOnly ? undefined : findCompiler();

function run(binary, args, cwd, options = {}) {
  const result = spawnSync(binary, args, {cwd, windowsHide: true, stdio: "inherit", ...options});
  if (result.error) throw result.error;
  if (result.status !== 0) throw Error(`${path.basename(binary)} 退出（${result.status}）`);
  return result.stdout?.trim();
}

function copy(source, destination, filter) {
  fs.mkdirSync(path.dirname(destination), {recursive: true});
  fs.cpSync(source, destination, {recursive: true, dereference: true, ...(filter ? {filter} : {})});
}

const required = [
  python, path.join(frontend, "node_modules", "next", "dist", "bin", "next"),
  path.join(engine, "vendor", "studymate", "package.json"),
  path.join(project, "preset", "skills", "local-qa", "SKILL.md"),
  path.join(project, "preset", "skills", "learning-coach", "SKILL.md"),
  path.join(project, "templates", "MEMORY.md"),
  path.join(electron, "electron.exe"),
];
const missing = required.filter(file => !fs.existsSync(file));
if (missing.length) throw Error("缺少构建文件，请先安装工程依赖。\n" + missing.join("\n"));

const basePython = run(python, ["-c", "import sys; print(sys.base_prefix)"], backend, {
  encoding: "utf8", stdio: ["ignore", "pipe", "inherit"], env: {...process.env, PYTHONUTF8: "1"},
});
run(process.execPath, [path.join(frontend, "node_modules", "next", "dist", "bin", "next"), "build"], frontend, {
  env: {...process.env, STUDYMATE_STANDALONE: "1", STUDYMATE_NEXT_DIST: dist, BACKEND_PORT: String(API_PORT),
    BACKEND_ORIGIN: `http://127.0.0.1:${API_PORT}`, NEXT_TELEMETRY_DISABLED: "1"},
});

fs.mkdirSync(release, {recursive: true});
// Keep the compiler's input path short even when the project lives deep in a Windows profile.
const temporary = fs.mkdtempSync(path.join(os.tmpdir(), "smp-"));
const stage = path.join(temporary, "StudyMate");
try {
  assemble(stage);
  const publications = [[stage, output]];
  if (compiler) {
    const setup = path.join(temporary, "installer");
    run(compiler, ["/Q", `/O${setup}`, `/DAppVersion=${require("./package.json").version}`,
      `/DPayloadDir=${stage}`, `/DTargetArchitecture=${architecture}`, path.join(__dirname, "StudyMate.iss")], __dirname);
    publications.push([path.join(setup, "StudyMate-Setup.exe"), installer]);
  }
  publish(publications);
  console.log(compiler ? installer : path.join(output, "StudyMate.exe"));
} finally {
  fs.rmSync(temporary, {recursive: true, force: true, maxRetries: 3});
}

function assemble(stage) {
  const resources = path.join(stage, "resources");
  const app = path.join(resources, "app");
  const runtime = path.join(resources, "studymate");
  const packagedPython = path.join(resources, "python");
  const packagedFrontend = path.join(runtime, "frontend");

  for (const entry of fs.readdirSync(electron)) {
    if (entry === "resources") continue;
    const source = path.join(electron, entry);
    if (entry === "locales") {
      for (const locale of ["zh-CN.pak", "en-US.pak"]) {
        copy(path.join(source, locale), path.join(stage, entry, locale));
      }
    } else {
      copy(source, path.join(stage, entry === "electron.exe" ? "StudyMate.exe" : entry));
    }
  }
  for (const file of ["package.json", "main.cjs", "runtime.cjs", "icon.png"]) {
    copy(path.join(__dirname, file), path.join(app, file));
  }
  copy(path.join(project, "LICENSE"), path.join(stage, "LICENSE-StudyMate.txt"));
  copy(path.join(project, "preset", "skills"), path.join(resources, "preset", "skills"));
  copy(path.join(project, "templates"), path.join(resources, "templates"));
  copy(path.join(backend, "app"), path.join(runtime, "backend", "app"),
    source => !["__pycache__", ".pytest_cache"].includes(path.basename(source)));
  copy(path.join(root, "engine", "scripts"), path.join(runtime, "engine", "scripts"),
    source => path.basename(source) !== "__pycache__");
  for (const file of ["package.json", "sm-export.mjs", "sm-lib.mjs", "sm-validate.mjs", "sm-workspace.mjs", "vendor"]) {
    copy(path.join(engine, file), path.join(runtime, "engine-node", file));
  }
  copy(path.join(frontend, dist, "standalone"), packagedFrontend);
  copy(path.join(frontend, dist, "static"), path.join(packagedFrontend, dist, "static"));
  copy(path.join(frontend, "public"), path.join(packagedFrontend, "public"));
  copy(process.execPath, path.join(resources, "node", "node.exe"));

  for (const entry of fs.readdirSync(basePython)) {
    if (entry === "python.exe" || entry === "DLLs" || entry === "LICENSE.txt" || entry.endsWith(".dll")) {
      copy(path.join(basePython, entry), path.join(packagedPython, entry));
    }
  }
  const baseLib = path.join(basePython, "Lib");
  copy(baseLib, path.join(packagedPython, "Lib"), source => {
    const relative = path.relative(baseLib, source).split(path.sep);
    return !["site-packages", "test", "tests", "ensurepip", "idlelib", "tkinter", "__pycache__"].some(name => relative.includes(name));
  });
  run(python, [path.join(__dirname, "copy-runtime-python.py"), path.join(backend, "requirements.lock.txt"),
    path.join(packagedPython, "Lib", "site-packages")], backend);
  run(path.join(packagedPython, "python.exe"), ["-c", "import app.desktop_app, sqlite3, ssl, uvicorn"],
    path.join(runtime, "backend"), {env: {...process.env, PYTHONHOME: packagedPython, PYTHONNOUSERSITE: "1",
      PYTHONPATH: "", PYTHONDONTWRITEBYTECODE: "1"}});
  fs.writeFileSync(path.join(resources, "studymate-release.json"), JSON.stringify({layout: 1}), "utf8");
}

function publish(entries) {
  const previous = fs.mkdtempSync(path.join(release, ".previous-"));
  const incoming = fs.mkdtempSync(path.join(release, ".incoming-"));
  const backups = [];
  const published = [];
  try {
    for (const [from, to] of entries) {
      const staged = path.join(incoming, path.basename(to));
      try {
        fs.renameSync(from, staged);
      } catch (error) {
        if (error.code !== "EXDEV") throw error;
        copy(from, staged);
      }
      const backup = path.join(previous, path.basename(to));
      if (fs.existsSync(to)) {
        fs.renameSync(to, backup);
        backups.push([backup, to]);
      }
      fs.renameSync(staged, to);
      published.push([to, staged]);
    }
  } catch (error) {
    for (const [from, to] of published.reverse()) fs.renameSync(from, to);
    for (const [from, to] of backups.reverse()) fs.renameSync(from, to);
    throw error;
  } finally {
    fs.rmSync(incoming, {recursive: true, force: true, maxRetries: 3});
  }
  fs.rmSync(previous, {recursive: true, force: true, maxRetries: 3});
}
