const assert = require("node:assert/strict");
const {randomUUID} = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const {performance} = require("node:perf_hooks");
const delay = require("node:timers/promises").setTimeout;
const {launchDesktop} = require("./desktop.cjs");

async function smoke() {
  const scratch = fs.mkdtempSync(path.join(os.tmpdir(), "lore-release-test-"));
  const copied = path.join(scratch, "离线 Lore");
  const data = path.join(scratch, "学习 数据");
  const release = process.env.LORE_RELEASE_DIR || path.resolve(__dirname, "../release");
  const installed = process.env.LORE_TEST_INSTALL_DIR;
  if (!installed) fs.cpSync(path.join(release, "Lore"), copied, {recursive: true});
  const executable = path.join(installed || copied, "Lore.exe");
  let app;

  async function start() {
    app = await launchDesktop({executable, data});
    await app.page.getByRole("heading", {name: "首页", exact: true}).waitFor();
  }

  async function request(route, method = "GET", body) {
    const result = await app.page.evaluate(async ({route, method, body}) => {
      const response = await fetch(route, {
        method, headers: {"Content-Type": "application/json"},
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: AbortSignal.timeout(30_000),
      });
      return {status: response.status, text: await response.text()};
    }, {route, method, body});
    assert.ok(result.status >= 200 && result.status < 300,
      `${method} ${route}: ${result.status} ${result.text}`);
    return new Response(result.text || null, {status: result.status});
  }

  const started = performance.now();
  let succeeded = false;
  try {
    await start();
    const startupMs = performance.now() - started;
    assert.match(await (await request("/courses")).text(), /Lore/);
    assert.match(await (await request("/practice")).text(), /Lore/);
    for (const route of ["/courses/__next.courses.__PAGE__.txt", "/settings/providers/__next.settings.providers.__PAGE__.txt"]) {
      assert.match(await (await request(route)).text(), /^0:|^\w+:I/m);
    }
    await request("/api/settings/onboarding", "POST");
    const jobPath = "/api/course-jobs/" + randomUUID();
    await request(jobPath, "PUT", {goal: "理解网络通信"});
    let job;
    for (let i = 0; i < 120; i++) {
      job = await (await request(jobPath)).json();
      if (job.status === "ready" || job.status === "failed") break;
      await delay(250);
    }
    assert.equal(job.status, "ready", job.error);
    const attachment = await app.page.evaluate(async () => {
      const form = new FormData();
      form.set("file", new File(["Lore package fixture"], "lore-test.txt", {type: "text/plain"}));
      const upload = await fetch("/api/uploads", {method: "POST", body: form});
      if (!upload.ok) throw Error(`Attachment upload failed: ${upload.status}`);
      const {id} = await upload.json();
      const download = await fetch(`/api/uploads/${id}/file`);
      if (!download.ok) throw Error(`Attachment download failed: ${download.status}`);
      return {id, text: await download.text()};
    });
    assert.equal(attachment.text, "Lore package fixture");
    const settings = await (await request("/api/settings")).json();
    const provider = settings.providers[0];
    Object.assign(provider, {api_key: "fixture-only", enabled: true, models: [{name: "fixture-chat", enabled: true}]});
    settings.active = {provider_id: provider.id, model: "fixture-chat"};
    await request("/api/settings", "PUT", settings);
    const stream = await app.page.evaluate(async (attachmentId) => {
      const response = await fetch("/api/chat/stream", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({message: "Lore fixture", attachment_ids: [attachmentId]}),
      });
      if (!response.ok) throw Error(`Chat stream failed: ${response.status}`);
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      const chunks = [];
      let first;
      let last;
      while (true) {
        const {value, done} = await reader.read();
        if (done) break;
        last = performance.now();
        first ??= last;
        chunks.push(decoder.decode(value, {stream: true}));
      }
      chunks.push(decoder.decode());
      return {contentType: response.headers.get("content-type"), text: chunks.join(""), span: last - first};
    }, attachment.id);
    assert.match(stream.contentType, /text\/event-stream/);
    assert.match(stream.text, /固定测试回复的第一段/);
    assert.match(stream.text, /第四段：本次回复到此结束/);
    assert.ok(stream.span >= 400, "The fixture stream was buffered instead of delivered incrementally.");
    const {slug, id: node} = job.course.target;
    const course = await (await request(`/api/courses/${slug}`)).json();
    assert.ok(course.graph.nodes.length);
    const reading = await (await request(`/api/courses/${slug}/nodes/${node}/reading`)).json();
    assert.match(reading.version, /^[a-f0-9]{64}$/);
    assert.match(reading.markdown, /^---/);
    assert.ok(reading.exercises.length);
    const exported = await (await request(`/api/courses/${slug}/reading`)).json();
    assert.match(await (await request(exported.url)).text(), /<title>[^<]*Lore/);
    const practice = await (await request(`/api/courses/${slug}/nodes/${node}/practice-state`)).json();
    assert.equal(practice.items[0].kind, "客观题");
    assert.equal("ans" in practice.items[0], false);

    for (let i = 0; i < 3; i++) await request(`/api/courses/${slug}`);
    const samples = [];
    for (let i = 0; i < 30; i++) {
      const started = performance.now();
      await (await request(`/api/courses/${slug}`)).json();
      samples.push(performance.now() - started);
    }
    samples.sort((a, b) => a - b);
    await app.page.evaluate(() => localStorage.setItem("lore-theme", "dark"));
    await app.close();
    app = undefined;
    const restart = performance.now();
    await start();
    const restartMs = performance.now() - restart;
    assert.equal(await app.page.evaluate(() => localStorage.getItem("lore-theme")), "dark");
    assert.equal((await (await request(jobPath)).json()).status, "ready");
    console.log(JSON.stringify({startupMs: Math.round(startupMs), restartMs: Math.round(restartMs), courseApiP95Ms: Math.round(samples[28]),
      samples: samples.length, checks: "course library, course generation, Markdown reader, static export, attachments, SSE, preference persistence, restart, crash cleanup"}));
    succeeded = true;
  } finally {
    await app?.close({crash: succeeded});
    if (succeeded) {
      const resolved = fs.realpathSync(scratch);
      if (path.dirname(resolved) === fs.realpathSync(os.tmpdir()) && path.basename(resolved).startsWith("lore-release-test-")) {
        await delay(1500);
        fs.rmSync(resolved, {recursive: true, force: true, maxRetries: 6, retryDelay: 350});
      }
    } else {
      console.error(`Isolated package test data: ${scratch}`);
      const log = path.join(data, "desktop-startup.log");
      if (fs.existsSync(log)) console.error(fs.readFileSync(log, "utf8").split(/\r?\n/).slice(-35).join("\n"));
    }
  }
}

smoke().catch(error => {console.error(error); process.exitCode = 1;});
