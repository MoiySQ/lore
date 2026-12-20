const fs = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "..");
const read = file => fs.readFileSync(path.join(root, file), "utf8");
const json = file => JSON.parse(read(file));
const version = json("desktop/package.json").version;
if (typeof version !== "string" || !/^(?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*)){2}$/.test(version)) {
  throw Error(`正式版必须使用无前导零的主版本.次版本.补丁版本：${version}`);
}

function check(file, actual) {
  if (actual !== version) throw Error(`${file} 版本为 ${actual}，应为 ${version}`);
}

for (const dir of ["desktop", "frontend"]) {
  const lock = json(`${dir}/package-lock.json`);
  check(`${dir}/package.json`, json(`${dir}/package.json`).version);
  check(`${dir}/package-lock.json`, lock.version);
  check(`${dir}/package-lock.json (root)`, lock.packages[""].version);
}
check("tauri.conf.json", json("desktop/src-tauri/tauri.conf.json").version);
const manifest = read("desktop/src-tauri/Cargo.toml").split(/^\[/m).find(part => part.startsWith("package]"));
const locked = read("desktop/src-tauri/Cargo.lock").split("[[package]]")
  .find(part => /^name = "lore-desktop"$/m.test(part));
for (const [file, entry] of [["Cargo.toml", manifest], ["Cargo.lock", locked]]) {
  check(file, entry?.match(/^version\s*=\s*"([^"]+)"/m)?.[1]);
}
const tag = `v${version}`;
if (process.env.GITHUB_REF_TYPE === "tag" && process.env.GITHUB_REF_NAME !== tag) {
  throw Error(`发布标签 ${process.env.GITHUB_REF_NAME} 与应用版本 ${tag} 不一致`);
}
if (require.main === module) console.log(tag);
module.exports = version;
