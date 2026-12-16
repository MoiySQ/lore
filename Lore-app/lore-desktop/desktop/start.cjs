const {spawn} = require("node:child_process");
const {prepareSource, root} = require("./build.cjs");

try {
  const executable = prepareSource();
  const app = spawn(executable, [], {
    cwd: root,
    detached: true,
    stdio: "ignore",
    env: {...process.env, STUDYMATE_SOURCE_ROOT: root, STUDYMATE_NODE_EXE: process.execPath},
  });
  app.once("error", error => { console.error(error); process.exitCode = 1; });
  app.unref();
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
