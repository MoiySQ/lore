const assert = require("node:assert/strict");
const {randomUUID} = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const {setTimeout: delay} = require("node:timers/promises");
const {launchDesktop} = require("./desktop.cjs");

async function verifyCourses(page) {
  async function request(route, method = "GET", body) {
    const result = await page.evaluate(async ({route, method, body}) => {
      const response = await fetch(route, {
        method, headers: {"Content-Type": "application/json"},
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: AbortSignal.timeout(30_000),
      });
      return {status: response.status, text: await response.text()};
    }, {route, method, body});
    assert.ok(result.status >= 200 && result.status < 300, `${method} ${route}: ${result.status} ${result.text}`);
    return JSON.parse(result.text);
  }

  const origin = new URL(page.url()).origin;
  const scenarios = [
    {goal: "用2节课学习数学一次方程", title: "一次方程求解", example: "3x+2=17", answer: "4"},
    {goal: "用2节课学习旅行英语问路", title: "旅行英语问路", example: "Go straight, then turn right.", answer: "left"},
    {goal: "用2节课学习CSV销售数据统计", title: "CSV 销售数据统计", example: "amount", answer: "18"},
  ];
  const completed = [];
  const screenshots = process.env.LORE_SMOKE_SCREENSHOTS;
  if (screenshots) fs.mkdirSync(screenshots, {recursive: true});

  async function checkLayout(selector, label) {
    const element = page.locator(selector).first();
    await element.waitFor({state: "visible"});
    assert.ok(await element.evaluate(el => el.scrollWidth <= el.clientWidth + 1), `${label}: horizontal overflow`);
    if (screenshots) await page.screenshot({path: path.join(screenshots, `${label}.png`)});
  }

  for (const [index, scenario] of scenarios.entries()) {
    const jobPath = "/api/course-jobs/" + randomUUID();
    await request(jobPath, "PUT", {goal: scenario.goal, all_lessons: true, web_search: false});
    let job;
    for (let attempt = 0; attempt < 120; attempt++) {
      job = await request(jobPath);
      if (["ready", "failed", "cancelled"].includes(job.status)) break;
      await delay(250);
    }
    assert.equal(job.status, "ready", job.error);
    assert.equal(job.course.name, scenario.title);
    assert.equal(job.course.lessons.length, 2);
    const {slug} = job.course.target;
    const route = `/courses?subject=${encodeURIComponent(slug)}`;
    const {graph} = await request(`/api/courses/${slug}`);
    const node = graph.nodes[1].id;
    const lessonRoute = `${route}&node=${encodeURIComponent(node)}`;
    const statePath = `/api/courses/${slug}/nodes/${node}/practice-state`;
    const initial = await request(statePath);
    assert.ok(initial.checkpoint);
    assert.equal(initial.items[1].kind, "运行结果");
    assert.equal("expected_output" in initial.items[1], false);

    await page.goto(origin + "/generate?view=task");
    await page.getByRole("heading", {name: scenario.title, exact: true}).waitFor();
    await page.getByRole("link", {name: "开始第一课"}).waitFor();
    await checkLayout(".course-task", `${index}-task`);
    await page.goto(origin + route);
    await page.getByRole("heading", {name: scenario.title, exact: true}).waitFor();
    await checkLayout(".course-overview", `${index}-overview`);
    const nav = page.getByRole("navigation", {name: "课程导航"});
    await nav.getByRole("link", {name: "路线图谱"}).click();
    await page.getByTestId("course-graph-canvas").waitFor();
    await checkLayout(".course-learning-layout", `${index}-graph`);
    await nav.getByRole("link", {name: "实践环境与资料"}).click();
    await page.getByRole("heading", {name: "实践环境与资料"}).waitFor();
    await checkLayout(".course-resources", `${index}-resources`);
    await nav.getByRole("link", {name: "课程大纲"}).click();
    await page.getByTestId(`outline-node-${node}`).click();
    await checkLayout('[data-testid="course-node-detail"]', `${index}-lesson-overview`);
    await page.goto(origin + lessonRoute + "&section=reading");
    const reader = page.getByRole("article", {name: "课件正文"});
    await reader.getByText(scenario.example, {exact: false}).first().waitFor();
    await checkLayout(".study-shell", `${index}-reader`);
    await page.goto(origin + lessonRoute + "&section=practice");
    const questions = page.getByRole("navigation", {name: "题号导航"});
    const output = page.getByRole("region", {name: "第 2 题 · 运行结果", exact: true});
    await questions.getByRole("button", {name: /第 2 题/}).click();
    await output.getByRole("textbox").fill(scenario.answer);
    await output.getByRole("button", {name: "提交答案"}).click();
    await output.getByText("运行结果正确").waitFor();
    await checkLayout(".practice-layout", `${index}-practice`);
    await questions.getByRole("button", {name: /第 4 题/}).click();
    await page.getByRole("region", {name: "作答区"}).getByRole("heading", {name: "独立验收", exact: true}).waitFor();
    completed.push({statePath, id: initial.items[1].id, answer: scenario.answer, lessonRoute, title: scenario.title});
    console.log(`WebView2 course checked: ${scenario.title}`);
  }

  for (const course of completed) {
    await page.goto(origin + course.lessonRoute + "&section=practice");
    const questions = page.getByRole("navigation", {name: "题号导航"});
    await questions.getByRole("button", {name: /第 2 题/}).click();
    await page.getByRole("region", {name: "第 2 题 · 运行结果", exact: true})
      .getByText("运行结果正确").waitFor();
    const state = await request(course.statePath);
    assert.equal(state.results[course.id].answer, course.answer);
    assert.equal(state.results[course.id].feedback.correct, true);
  }
  const samples = [];
  for (let index = 0; index < 30; index++) {
    const started = performance.now();
    await request(completed[index % completed.length].statePath);
    samples.push(performance.now() - started);
  }
  samples.sort((a, b) => a - b);
  console.log(`WebView2 practice API P95: ${Math.round(samples[28])} ms (30 samples)`);
}

async function smoke() {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), "lore-shell-"));
  const packaged = process.argv.includes("--release");
  const release = process.env.LORE_RELEASE_DIR || path.resolve(__dirname, "../release");
  const executable = packaged ? path.join(release, "Lore", "Lore.exe") : process.env.LORE_TEST_SOURCE_EXE;
  const app = await launchDesktop({executable, data, source: !packaged});
  let passed = false;
  try {
    const page = app.page;
    const pageErrors = [];
    page.on("pageerror", error => pageErrors.push(error.message));
    page.on("response", response => {
      const url = new URL(response.url());
      if (url.pathname.includes("/__next.") && response.status() >= 400) {
        pageErrors.push(`${response.status()} ${url.pathname}`);
      }
    });
    await page.getByRole("heading", {name: "连接 AI 学习助手", exact: true}).waitFor({timeout: 90_000});
    const viewport = await page.evaluate(() => ({
      width: innerWidth, height: innerHeight, scale: devicePixelRatio,
      availableWidth: screen.availWidth, availableHeight: screen.availHeight,
    }));
    console.log("WebView2 startup viewport", viewport);
    assert.ok(viewport.width <= viewport.availableWidth && viewport.height <= viewport.availableHeight);
    assert.ok(await page.getByRole("button", {name: "暂不启用"}).evaluate(el =>
      el.getBoundingClientRect().bottom <= innerHeight));
    assert.equal(new URL(page.url()).pathname, "/");
    assert.equal(await page.evaluate(async () => (await fetch("/api/account")).status), 404);
    await app.duplicate();
    await page.getByRole("button", {name: "暂不启用"}).click();
    await page.getByRole("heading", {name: "首页", exact: true}).waitFor();
    await page.getByRole("link", {name: "打开课程库"}).click();
    await page.waitForURL("**/courses");
    await verifyCourses(page);
    assert.deepEqual(pageErrors, []);
    passed = true;
  } finally {
    await app.close();
    if (passed) {
      const tempRoot = path.resolve(os.tmpdir());
      const candidate = path.resolve(data);
      const relative = path.relative(tempRoot, candidate);
      assert.ok(relative && !relative.startsWith(`..${path.sep}`) && relative !== ".." &&
        !path.isAbsolute(relative), "Smoke data directory escaped the OS temp directory.");
      assert.match(path.basename(candidate), /^lore-shell-/);
      fs.rmSync(candidate, {recursive: true, force: true, maxRetries: 8, retryDelay: 250});
    }
  }
  console.log("Tauri window, onboarding, course library, single instance and service shutdown passed.");
}

smoke().catch(error => {console.error(error); process.exitCode = 1;});
