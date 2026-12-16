const assert = require("node:assert/strict");
const { randomBytes, randomUUID } = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { performance } = require("node:perf_hooks");
const delay = require("node:timers/promises").setTimeout;

async function smoke() {
  const scratch = fs.mkdtempSync(path.join(os.tmpdir(), "studymate-release-test-"));
  const copied = path.join(scratch, "离线 StudyMate");
  const data = path.join(scratch, "学习 数据");
  const release = process.env.STUDYMATE_RELEASE_DIR ?? path.resolve(__dirname, "../release");
  fs.cpSync(path.join(release, "StudyMate"), copied, {recursive: true});
  const resources = path.join(copied, "resources");
  const root = path.join(resources, "studymate");
  const { desktopRuntime, origin, header } = require(path.join(resources, "app", "runtime.cjs"));
  const token = randomBytes(24).toString("hex");
  process.env.PATH = path.join(process.env.SystemRoot, "System32");
  process.env.STUDYMATE_E2E_FIXTURE = "1";
  process.env.STUDYMATE_CONFIG = path.join(data, "config.yaml");
  const runtimes = [];

  function service() {
    const runtime = desktopRuntime(root, token, {data, resources});
    runtimes.push(runtime);
    return runtime;
  }

  async function request(route, method = "GET", body) {
    const response = await fetch(origin + route, {
      method, headers: {[header]: token, "Content-Type": "application/json"},
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(30_000),
    });
    assert.ok(response.ok, `${method} ${route}: ${response.status} ${await response.clone().text()}`);
    return response;
  }

  const start = performance.now();
  let succeeded = false;
  try {
    const first = service();
    await first.start();
    const startupMs = performance.now() - start;
    assert.match(await (await request("/sample")).text(), /StudyMate/);
    assert.match(await (await request("/practice")).text(), /StudyMate/);
    await request("/api/settings/onboarding", "POST");
    await request("/api/sample-progress", "PUT");
    const jobPath = "/api/course-jobs/" + randomUUID();
    await request(jobPath, "PUT", {goal: "理解网络通信"});
    let job;
    for (let i = 0; i < 120; i++) {
      job = await (await request(jobPath)).json();
      if (job.status === "ready" || job.status === "failed") break;
      await delay(250);
    }
    assert.equal(job.status, "ready", job.error);
    const {slug} = job.course.target;
    const course = await (await request(`/api/courses/${slug}`)).json();
    assert.ok(course.graph.nodes.length);
    const reading = await (await request(`/api/courses/${slug}/reading`)).json();
    assert.ok(reading.version);
    assert.match(await (await request(reading.url)).text(), /studymate-client\.js/);
    const readerAsset = new URL("studymate-client.js", origin + reading.url).pathname;
    const bridge = await (await request(readerAsset)).text();
    assert.match(bridge, /studymate:reader-position/);
    assert.match(bridge, /studymate:reader-practice/);
    const practice = await (await request(`/api/courses/${slug}/nodes/${job.course.target.id}/practice-state`)).json();
    assert.equal(practice.items[0].kind, "客观题");
    assert.equal("ans" in practice.items[0], false);

    for (let i = 0; i < 3; i++) await request(`/api/courses/${slug}`);
    const samples = [];
    for (let i = 0; i < 30; i++) {
      const start = performance.now();
      await (await request(`/api/courses/${slug}`)).json();
      samples.push(performance.now() - start);
    }
    samples.sort((a, b) => a - b);
    first.stop();
    for (let i = 0; i < 25; i++) {
      const health = await fetch(origin + "/api/health", {signal: AbortSignal.timeout(350)}).catch(() => null);
      if (!health) break;
      await delay(100);
    }
    const restart = performance.now();
    await service().start();
    const restartMs = performance.now() - restart;
    assert.equal((await (await request("/api/sample-progress")).json()).complete, true);
    assert.equal((await (await request(jobPath)).json()).status, "ready");
    console.log(JSON.stringify({startupMs: Math.round(startupMs), restartMs: Math.round(restartMs), courseApiP95Ms: Math.round(samples[28]),
      samples: samples.length, checks: "sample, course generation, reader export, restart"}));
    succeeded = true;
  } finally {
    for (const runtime of runtimes) runtime.stop();
    if (succeeded) {
      const resolved = fs.realpathSync(scratch);
      if (path.dirname(resolved) === fs.realpathSync(os.tmpdir()) && path.basename(resolved).startsWith("studymate-release-test-")) {
        await delay(1500);
        fs.rmSync(resolved, {recursive: true, force: true, maxRetries: 6, retryDelay: 350});
      }
    } else {
      console.error(`Isolated package test data: ${scratch}`);
      const log = path.join(data, "desktop-startup.log");
      if (fs.existsSync(log)) console.error(fs.readFileSync(log, "utf8"));
    }
  }
}

smoke().catch(error => {console.error(error); process.exitCode = 1;});
