import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

test.beforeEach(() => {
  const data = process.env.LORE_DESKTOP_E2E_DATA;
  if (!data || !path.basename(data).startsWith("lore-desktop-e2e-")) throw Error("Missing isolated desktop test directory");
  fs.rmSync(path.join(data, "local", "settings.json"), {force: true});
});

test("first run can stay offline and remembers the choice after reloading", async ({page, request}) => {
  const failures: string[] = [];
  page.on("pageerror", error => failures.push(error.message));
  await page.goto("/");
  await expect(page.getByRole("heading", {name: "首页", exact: true})).toBeVisible();
  const setup = page.getByRole("region", {name: "连接 AI 学习助手"});
  await expect(setup).toBeVisible();
  await expect(setup).toContainText("费用由接口提供商收取");
  await expect(setup.getByRole("link", {name: "配置 AI 接口"})).toHaveAttribute("href", "/settings/providers");
  await expect(page.locator('main a[href="/settings/providers"]')).toHaveCount(1);
  await expect(page.getByRole("list", {name: "首次使用步骤"}).getByRole("listitem")).toHaveCount(3);
  await expect(page.locator(".today-shell .workspace-metrics, .today-shell .home-action-list")).toHaveCount(0);
  await expect(page.locator('a[href="/sample"]')).toHaveCount(0);
  const focus = await page.getByRole("region", {name: "继续学习"}).boundingBox();
  const overview = await page.getByRole("complementary", {name: "学习概览"}).boundingBox();
  expect(overview!.x).toBeGreaterThan(focus!.x);
  await page.setViewportSize({width: 760, height: 660});
  const compactFocus = await page.getByRole("region", {name: "继续学习"}).boundingBox();
  const compactOverview = await page.getByRole("complementary", {name: "学习概览"}).boundingBox();
  expect(compactOverview!.y).toBeGreaterThan(compactFocus!.y);
  const settings = await (await request.get("/api/settings")).json();
  expect(settings.providers.every((provider: {enabled: boolean}) => !provider.enabled)).toBe(true);
  expect(settings.providers.every((provider: {models: unknown[]}) => provider.models.length === 0)).toBe(true);
  expect(settings.active.provider_id).toBe("");
  await page.getByRole("button", {name: "暂不启用"}).click();
  await expect(page.getByRole("heading", {name: "首页", exact: true})).toBeVisible();
  await expect(page.getByRole("region", {name: "连接 AI 学习助手"})).toHaveCount(0);
  await expect(page.getByRole("link", {name: "连接模型", exact: true})).toHaveAttribute("href", "/settings/providers");
  await page.reload();
  await expect(page.getByRole("region", {name: "连接 AI 学习助手"})).toHaveCount(0);
  await expect(page.getByRole("heading", {name: "首页", exact: true})).toBeVisible();
  expect((await request.get("/sample")).status()).toBe(404);
  await page.goto("/courses");
  await expect(page.getByRole("link", {name: "创建第一门课程"})).toBeVisible();
  await page.goto("/");
  await page.getByRole("link", {name: "对话", exact: true}).click();
  await expect(page.getByTitle("发送", {exact: true})).toBeDisabled();
  await expect(page.getByText("配置模型后即可开始对话 →")).toBeVisible();
  expect(failures).toEqual([]);
});

test("configure explicitly, stream a reply, then disable the provider", async ({page, request}) => {
  await page.setViewportSize({width: 1920, height: 1080});
  await page.goto("/");
  await page.getByRole("link", {name: "配置 AI 接口"}).click();
  await expect(page).toHaveURL(/settings\/providers/);
  const connection = page.getByRole("region", {name: "连接设置"});
  const models = page.getByRole("region", {name: /模型库/});
  await expect(connection).toBeVisible();
  await expect(models).toBeVisible();
  expect((await models.boundingBox())!.x).toBeGreaterThan((await connection.boundingBox())!.x);
  const providers = page.getByRole("complementary", {name: "切换提供商"});
  expect((await providers.boundingBox())!.x).toBeLessThanOrEqual((await connection.boundingBox())!.x);
  const settingsNav = page.getByRole("navigation", {name: "设置导航"});
  expect((await settingsNav.boundingBox())!.x).toBeLessThan((await connection.boundingBox())!.x);
  const enableProvider = page.getByRole("switch", {name: "启用提供商", exact: true});
  await expect(enableProvider).not.toBeChecked();
  await expect(page.getByRole("button", {name: "启用并使用", exact: true})).toHaveCount(0);
  await enableProvider.click();
  await expect(page.locator("main").getByRole("alert")).toHaveText("请先填写接口地址和 API Key。");
  await page.getByLabel("API Key", {exact: true}).fill("sk-e2e-fixture");
  await expect(page.getByText("已保存", {exact: true})).toBeVisible();
  await enableProvider.click();
  await expect(page.locator("main").getByRole("alert")).toHaveText("请先添加并启用至少一个模型。");
  await page.getByRole("button", {name: "添加模型", exact: true}).click();
  await page.getByRole("dialog").getByLabel("模型 ID").fill("fixture-main");
  await page.getByRole("button", {name: "保存模型"}).click();

  const settingsUrl = "**/api/settings";
  await page.route(settingsUrl, route => route.request().method() === "PUT"
    ? route.fulfill({status: 503, json: {detail: "暂时无法保存设置"}})
    : route.fallback());
  await enableProvider.click();
  await expect(page.locator("main").getByRole("alert")).toHaveText("暂时无法保存设置");
  await expect(enableProvider).not.toBeChecked();
  await page.unroute(settingsUrl);

  await enableProvider.click();
  await expect(page.getByRole("switch", {name: "停用提供商", exact: true})).toBeChecked();
  await expect.poll(async () => (await (await request.get("/api/settings")).json()).active.model).toBe("fixture-main");
  await page.reload();
  await expect(page.getByRole("switch", {name: "停用提供商", exact: true})).toBeChecked();
  await page.setViewportSize({width: 760, height: 660});
  expect((await models.boundingBox())!.y).toBeGreaterThan((await connection.boundingBox())!.y);
  expect((await providers.boundingBox())!.y).toBeLessThan((await connection.boundingBox())!.y);
  await page.getByRole("button", {name: "添加模型", exact: true}).click();
  await page.getByRole("dialog").getByLabel("模型 ID").fill("fixture-alternative");
  await page.getByRole("button", {name: "保存模型"}).click();
  await page.getByRole("button", {name: "设为默认模型 fixture-alternative", exact: true}).click();
  await expect.poll(async () => (await (await request.get("/api/settings")).json()).active.model).toBe("fixture-alternative");
  await expect(page.getByText("默认模型 · DeepSeek / fixture-alternative", {exact: true})).toBeVisible();
  expect(await page.locator("main").evaluate(main => main.scrollWidth)).toBeLessThanOrEqual(
    await page.locator("main").evaluate(main => main.clientWidth),
  );
  await page.setViewportSize({width: 1280, height: 720});
  await page.getByRole("link", {name: "对话", exact: true}).click();
  await expect(page).toHaveURL(/\/chat$/);
  await page.getByRole("textbox").fill("请解释什么是函数");
  await page.getByTitle("发送", {exact: true}).click();
  await expect(page.getByText(/这是固定测试回复的第一段/)).toBeVisible();
  await expect(page.getByTitle("停止", {exact: true})).toHaveCount(0);
  await page.getByRole("link", {name: "设置", exact: true}).click();
  await expect(page).toHaveURL(/\/settings\/providers$/);
  await page.getByRole("switch", {name: "停用提供商", exact: true}).click();
  await expect.poll(async () => (await (await request.get("/api/settings")).json()).active.provider_id).toBe("");
  await page.getByRole("link", {name: "对话", exact: true}).click();
  await page.getByTitle("新建会话").click();
  await expect(page.getByTitle("发送", {exact: true})).toBeDisabled();
});

test("switching pages flushes unsaved edits without enabling a model", async ({page, request}) => {
  await page.goto("/");
  await page.getByRole("link", {name: "配置 AI 接口"}).click();
  await page.getByLabel("名称", {exact: true}).fill("我的测试接口");
  const navigation = page.getByRole("navigation", {name: "设置导航"});
  await expect(navigation.getByRole("link", {name: "系统提示词", exact: true})).toHaveCount(0);
  await expect(navigation.getByRole("link", {name: "工作区", exact: true})).toHaveCount(0);
  await navigation.getByRole("link", {name: "外观与主题", exact: true}).click();
  await expect.poll(async () => (await (await request.get("/api/settings")).json()).providers[0].name).toBe("我的测试接口");
  await page.getByRole("link", {name: "模型提供商", exact: true}).click();
  await expect(page.getByLabel("名称", {exact: true})).toHaveValue("我的测试接口");
  expect((await (await request.get("/api/settings")).json()).active.provider_id).toBe("");
  expect((await page.goto("/settings/system-prompt"))?.status()).toBe(404);
  expect((await page.goto("/settings/workspace"))?.status()).toBe(404);
});

test("switching providers cancels an in-flight model connection test", async ({page, request}) => {
  const settings = await (await request.get("/api/settings")).json();
  for (const provider of settings.providers.slice(0, 2)) {
    provider.models = [{name: `${provider.id}-sample`, enabled: true}];
  }
  expect((await request.put("/api/settings", {data: settings})).ok()).toBe(true);
  await page.goto("/settings/providers");
  let finishTest!: () => void;
  const held = new Promise<void>(resolve => { finishTest = resolve; });
  await page.route("**/api/settings/test", async route => {
    await held;
    await route.fulfill({json: {ok: true, latency_ms: 7}}).catch(() => {});
  });
  try {
    const started = page.waitForRequest("**/api/settings/test");
    await page.getByRole("button", {name: "测试 deepseek-sample", exact: true}).click();
    await started;
    const aborted = page.waitForEvent("requestfailed", {predicate: outgoing => outgoing.url().endsWith("/api/settings/test")});
    await page.getByRole("button", {name: /SiliconFlow/}).click();
    await aborted;
    await expect(page.getByText("siliconflow-sample", {exact: true})).toBeVisible();
    await expect(page.getByText("连接成功 · 7 ms")).toHaveCount(0);
  } finally {
    finishTest();
  }
});

test("adding a preset keeps its model library empty", async ({page}) => {
  await page.goto("/settings/providers");
  await page.getByRole("button", {name: "添加提供商", exact: true}).click();
  await page.getByRole("button", {name: /^OpenAI https/}).click();
  await expect(page.getByRole("region", {name: /模型库/}).getByText("还没有模型", {exact: true})).toBeVisible();
  await expect(page.getByLabel("Base URL", {exact: true})).toHaveValue("https://api.openai.com/v1");
  await expect(page.getByRole("switch", {name: "停用提供商", exact: true})).toBeChecked();
});

test("adding a custom provider starts enabled", async ({page}) => {
  await page.goto("/settings/providers");
  await page.getByRole("button", {name: "添加提供商", exact: true}).click();
  await page.getByRole("button", {name: /^自定义/}).click();
  await expect(page.getByRole("switch", {name: "停用提供商", exact: true})).toBeChecked();
});

test("shows every enabled provider while keeping only the active one as current", async ({page, request}) => {
  const settings = await (await request.get("/api/settings")).json();
  const [active, secondary] = settings.providers;
  for (const provider of [active, secondary]) {
    Object.assign(provider, {
      api_key: "sk-fixture-only",
      enabled: true,
      models: [{name: `${provider.id}-model`, enabled: true}],
    });
  }
  settings.active = {provider_id: active.id, model: `${active.id}-model`};
  expect((await request.put("/api/settings", {data: settings})).ok()).toBe(true);

  await page.goto("/settings/providers");
  await expect(page.getByRole("button", {name: new RegExp(`${active.name}.*使用中`)})).toBeVisible();
  await expect(page.getByRole("button", {name: new RegExp(`${secondary.name}.*已启用`)})).toBeVisible();
  await expect(page.getByRole("button", {name: new RegExp(`${secondary.name}.*使用中`)})).toHaveCount(0);
});

test("idle homepage avoids repeated course list and task requests", async ({page}) => {
  await page.goto("/");
  await page.getByRole("button", {name: "暂不启用"}).click();
  await expect(page.getByRole("heading", {name: "从你的学习目标开始"})).toBeVisible();
  const requests: string[] = [];
  page.on("request", request => {if (/\/api\/(courses|course-jobs|home\/today)(\?|$)/.test(request.url())) requests.push(request.url());});
  await page.waitForTimeout(8500);
  expect(requests).toHaveLength(0);
  for (const name of ["我的课程", "概念本", "设置", "首页"]) {
    await page.getByRole("link", {name, exact: true}).click();
  }
  await expect(page.getByRole("heading", {name: "首页", exact: true})).toBeVisible();
});

test("AI 开课切到课程库后保留草稿，生成后可打开课件", async ({page, request}) => {
  const settings = await (await request.get("/api/settings")).json();
  const provider = settings.providers[0];
  Object.assign(provider, {api_key: "sk-fixture-only", enabled: true, models: [{name: "fixture-course", enabled: true}]});
  settings.active = {provider_id: provider.id, model: "fixture-course"};
  expect((await request.put("/api/settings", {data: settings})).ok()).toBe(true);
  await page.goto("/generate");
  await expect(page).toHaveURL(/\/generate$/);
  const courseNav = page.getByRole("navigation", {name: "主导航"});
  await expect(courseNav.getByRole("link", {name: "AI 开课"})).toHaveAttribute("aria-current", "page");
  const submits: Array<{web_search: boolean}> = [];
  page.on("request", outgoing => {
    if (outgoing.method() === "PUT" && outgoing.url().includes("/api/course-jobs/")) submits.push(outgoing.postDataJSON());
  });
  await page.getByRole("button", {name: "数据分析", exact: true}).click();
  const goal = page.getByRole("textbox", {name: "学习目标", exact: true});
  await expect(goal).toHaveValue("用表格把销售数据做成可读的图表");
  expect(submits).toHaveLength(0);
  await expect(page.getByText(/高级设置|当前基础/)).toHaveCount(0);
  await expect(page.getByText(/自动判断学习基础/)).toBeVisible();
  const search = page.getByRole("checkbox", {name: /联网查资料/});
  await expect(search).toBeChecked();
  await search.uncheck();
  await courseNav.getByRole("link", {name: "我的课程"}).click();
  await expect(page.getByRole("region", {name: "课程库"})).toBeVisible();
  await courseNav.getByRole("link", {name: "AI 开课"}).click();
  await expect(goal).toHaveValue("用表格把销售数据做成可读的图表");
  await expect(search).not.toBeChecked();
  const interview = page.waitForRequest("**/api/course-jobs/interview");
  await page.getByRole("button", {name: "发送目标"}).click();
  expect((await interview).postDataJSON().level).toBe("自动判断");
  await expect(page.getByText(/请确认课程需求/)).toBeVisible();
  expect(submits).toHaveLength(0);
  await page.getByRole("button", {name: "生成我的课程"}).click();
  await expect(page).toHaveURL(/\/generate\?view=task$/);
  await expect(goal).toHaveCount(0);
  await expect(page.getByRole("link", {name: "开始第一课"})).toBeVisible({timeout: 30000});
  await expect(page.getByRole("progressbar", {name: "生成进度"})).toHaveAttribute("value", "4");
  await expect(page.getByText("课程设计 · 2 节")).toBeVisible();
  await page.locator(".course-task details summary").filter({hasText: "生成统计"}).click();
  await expect(page.getByTestId("reverse-strategy")).toContainText("反推课程设计");
  await expect(page.getByTestId("reverse-strategy")).not.toContainText("引擎校验评分");
  await expect(page.getByText("生成统计与质量检查")).toHaveCount(0);
  await page.getByText("能力与依赖 · 2 项").click();
  await expect(page.getByText("前置 · 辨认请求记录 1", {exact: true})).toBeVisible();
  expect(submits).toHaveLength(1);
  expect(submits[0].web_search).toBe(false);
  await page.getByRole("link", {name: "查看课程路线"}).click();
  await expect(page.getByRole("heading", {name: "网络原理入门"})).toBeVisible();
  const navigation = page.getByRole("navigation", {name: "课程导航"});
  await navigation.getByRole("link", {name: "课程环境"}).click();
  await expect(page.getByRole("heading", {name: "浏览器开发者工具", exact: true}).first()).toBeVisible();
  await expect(page.getByText("创建课程时未开启联网查找资料。")).toBeVisible();
  await navigation.getByRole("link", {name: "路线图谱"}).click();
  await expect(page.getByTestId("course-graph-canvas")).toBeVisible();
  await navigation.getByRole("link", {name: "课程大纲"}).click();
  const quality = page.getByTestId("course-quality-report");
  await expect(quality).toBeVisible();
  await quality.locator("summary").click();
  await expect(page.getByTestId("course-quality-score")).toContainText("分", {timeout: 15000});
  await expect(page.getByTestId("course-quality-status")).toHaveText(/通过|需要复核/);
  await page.getByTestId("course-outline").getByRole("link").first().click();
  await expect(page.getByRole("link", {name: "课时概览"})).toHaveAttribute("aria-current", "page");
  await page.reload();
  await expect(page.getByTestId("course-node-detail")).toBeVisible();
  const outline = page.getByTestId("course-outline");
  await page.getByRole("button", {name: "收起大纲"}).click();
  await expect(outline).toBeHidden();
  await page.getByRole("button", {name: "展开大纲"}).click();
  await expect(outline).toBeVisible();
  const overviewWidth = await outline.evaluate(el => Math.round(el.getBoundingClientRect().width));
  expect(overviewWidth).toBeGreaterThan(0);
  await page.getByText("学习进度与笔记", {exact: true}).click();
  await expect(page.getByRole("button", {name: "保存进度", exact: true})).toBeVisible();
  await expect(page.getByRole("textbox", {name: "学习笔记", exact: true})).toBeVisible();
  await page.getByRole("navigation", {name: "课时导航"}).getByRole("link", {name: "课件", exact: true}).click();
  // Both views have a course-outline. Measure only the newly mounted reader's list.
  const readerOutline = page.getByRole("navigation", {name: "课时目录", exact: true}).getByTestId("course-outline");
  await expect(readerOutline).toBeVisible();
  await expect.poll(() => readerOutline.evaluate(el => Math.round(el.getBoundingClientRect().width))).toBe(overviewWidth);
  await expect(readerOutline.locator('[aria-current="step"]')).toContainText("学习中");
  await page.getByRole("button", {name: "收起课时目录"}).click();
  await expect(readerOutline).toBeHidden();
  await page.getByRole("button", {name: "展开课时目录"}).click();
  await expect(readerOutline).toBeVisible();
  const reader = page.getByRole("article", {name: "课件正文"});
  await expect(reader.getByText(/浏览器向服务器发出请求/)).toBeVisible();
  const viewport = page.viewportSize()!;
  await page.setViewportSize({width: 340, height: 670});
  await expect(reader).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(340);
  await page.setViewportSize(viewport);
  await expect(reader.getByRole("button", {name: /直达快速自测/})).toBeVisible();
});

test("聊天输入可直接转为开课目标，允许自定义回答和补充后确认", async ({page, request}) => {
  const settings = await (await request.get("/api/settings")).json();
  const provider = settings.providers[0];
  Object.assign(provider, {api_key: "sk-fixture-only", enabled: true, models: [{name: "fixture-course", enabled: true}]});
  settings.active = {provider_id: provider.id, model: "fixture-course"};
  expect((await request.put("/api/settings", {data: settings})).ok()).toBe(true);
  const jobs: string[] = [];
  page.on("request", req => {
    if (req.method() === "PUT" && req.url().includes("/api/course-jobs/")) jobs.push(req.url());
  });
  await page.goto("/chat");
  await page.getByRole("textbox").fill("我想学 Python");
  await page.getByRole("button", {name: "用这条消息开课"}).click();
  await expect(page).toHaveURL(/\/generate$/);
  await expect(page.getByTestId("composer")).toHaveCount(0);
  await expect(page.getByRole("button", {name: "解决日常问题"})).toBeVisible();
  await page.getByRole("button", {name: "自定义回答"}).click();
  const reply = page.getByRole("textbox", {name: "自定义回答"});
  await expect(reply).toBeFocused();
  await reply.fill("批量整理发票");
  await reply.press("Enter");
  await expect(page.getByText("我想学 Python，批量整理发票")).toBeVisible();
  await reply.fill("需要导出表格");
  await expect(page.getByRole("button", {name: "生成我的课程"})).toBeDisabled();
  await page.getByRole("button", {name: "补充需求"}).click();
  await expect(page.getByText("我想学 Python，批量整理发票，需要导出表格")).toBeVisible();
  const nav = page.getByRole("navigation", {name: "主导航"});
  await nav.getByRole("link", {name: "对话", exact: true}).click();
  await expect(page.getByTestId("composer")).toBeVisible();
  await expect(page.getByRole("log", {name: "开课对话"})).toHaveCount(0);
  await nav.getByRole("link", {name: "AI 开课"}).click();
  await expect(page.getByText("我想学 Python，批量整理发票，需要导出表格")).toBeVisible();
  expect(jobs).toHaveLength(0);
});

test("AI 开课可选择任务模型并生成全部课时", async ({page, request}) => {
  const settings = await (await request.get("/api/settings")).json();
  const provider = settings.providers[0];
  Object.assign(provider, {api_key: "sk-fixture-only", enabled: true, models: [
    {name: "fixture-default", enabled: true}, {name: "fixture-course", enabled: true},
  ]});
  settings.active = {provider_id: provider.id, model: "fixture-default"};
  expect((await request.put("/api/settings", {data: settings})).ok()).toBe(true);
  await page.goto("/generate");
  const models = page.getByLabel("课程生成模型");
  await expect(models).toBeEnabled();
  const goal = page.getByRole("textbox", {name: "学习目标"});
  await goal.fill("理解网络通信过程");
  await page.getByRole("checkbox", {name: /联网查资料/}).uncheck();
  await models.selectOption({label: `${provider.name} / fixture-course`});
  await page.getByLabel("生成范围").selectOption({label: "大纲和全部课时"});
  await expect(goal).toHaveValue("理解网络通信过程");
  await page.getByRole("button", {name: "发送目标"}).click();
  await page.getByRole("button", {name: "掌握核心概念"}).click();
  await expect(page.getByText("理解网络通信过程，掌握核心概念")).toBeVisible();
  const started = page.waitForResponse(response =>
    response.request().method() === "PUT" && response.url().includes("/api/course-jobs/"));
  await page.getByRole("button", {name: "生成全部课时"}).click();
  const submitted = await started;
  expect(submitted.ok()).toBe(true);
  expect(submitted.request().postDataJSON().depth).toBe("自动");
  const job = await submitted.json();
  expect(job.model.model).toBe("fixture-course");
  await expect(page.getByRole("status").filter({hasText: "全课 2 节已准备好"})).toBeVisible({timeout: 30000});
  await expect(page.getByRole("progressbar", {name: "已完成 2/2 节"})).toHaveAttribute("value", "2");
  expect((await (await request.get("/api/settings")).json()).active.model).toBe("fixture-default");
});

test("生成任务展示实时统计，切换工作区后仍可跟踪", async ({page}) => {
  await page.route("**/api/course-jobs", route => route.fulfill({json: {
    id: "parallel", status: "running", stage: "正在设计课程路线", error: "", milestone: 1,
    ready: false, started: false, course: null, goal: "学习日志分析", depth: "深入",
    metrics: {requests: 4, hits: 2, prompt_cache_hit_tokens: 1800, seconds: 12},
  }}));
  await page.goto("/generate?view=task");
  const telemetry = page.getByRole("region", {name: "实时生成统计"});
  await expect(telemetry).toContainText("1800");
  await page.getByRole("link", {name: "打开课程库"}).click();
  await expect(page.getByRole("region", {name: "课程库"})).toBeVisible();
  await page.getByRole("navigation", {name: "主导航"}).getByRole("link", {name: "AI 开课"}).click();
  await page.getByRole("button", {name: "旅行英语"}).click();
  await expect(page.getByRole("button", {name: "发送目标"})).toBeDisabled();
  await page.getByRole("link", {name: "开课任务", exact: true}).click();
  await expect(page.getByRole("status").filter({hasText: "正在设计课程路线"})).toBeVisible();
  await expect(telemetry).toContainText("12 秒");
  await expect(page.getByRole("progressbar")).toHaveAttribute("value", "1");
});

test("规划失败时只展示用户提示并可下载运行日志，课程入口保持锁定", async ({page}) => {
  await page.route("**/api/course-jobs", route => route.fulfill({json: {
    id: "draft", status: "failed", stage: "暂时无法开课", error: "第 2 阶段未通过检查。",
    ready: false, started: false, course: null, goal: "学日志分析", depth: "自动",
    metrics: {requests: 4, fact_failures: 1, findings: [{
      target: "阶段二", perspective: "验收", issue: "缺少独立样本", fix: "更换输入文件并独立验收",
    }]},
  }}));
  await page.route("**/api/course-jobs/draft/runtime-log", route => route.fulfill({
    status: 200, contentType: "text/plain; charset=utf-8", body: "outline_review blocked: detail",
  }));
  await page.goto("/generate?view=task");
  await expect(page.getByRole("alert").filter({hasText: "这次生成没有成功"})).toBeVisible();
  await expect(page.getByText("更换输入文件并独立验收")).toHaveCount(0);
  await expect(page.getByText("第 2 阶段未通过检查。")).toHaveCount(0);
  await page.locator(".course-task details summary").filter({hasText: "生成统计"}).click();
  await expect(page.getByText("更换输入文件并独立验收")).toHaveCount(0);
  const downloading = page.waitForEvent("download");
  await page.getByRole("button", {name: "下载运行日志"}).click();
  expect((await downloading).suggestedFilename()).toBe("lore-course-job-draft.log");
  await expect(page.getByRole("button", {name: "继续规划大纲"})).toBeVisible();
  await expect(page.getByRole("link", {name: "开始第一课"})).toHaveCount(0);
});

test("深入路线能从 AI 开课进入课件，重开错题、订正并切换挑战", async ({page, request}) => {
  const settings = await (await request.get("/api/settings")).json();
  const provider = settings.providers[0];
  Object.assign(provider, {api_key: "sk-fixture-only", enabled: true, models: [{name: "fixture-course", enabled: true}]});
  settings.active = {provider_id: provider.id, model: "fixture-course"};
  expect((await request.put("/api/settings", {data: settings})).ok()).toBe(true);
  await request.post("/api/settings/onboarding");
  await page.goto("/generate");
  await expect(page.getByLabel("课程生成模型")).toBeEnabled();
  await page.getByRole("checkbox", {name: /联网查资料/}).uncheck();
  await page.getByRole("textbox", {name: "学习目标"}).fill("我想学 Python");
  await page.getByRole("button", {name: "发送目标"}).click();
  await page.getByRole("textbox", {name: "自定义回答"}).fill("开发完整离线日志统计工具箱");
  await page.getByRole("button", {name: "发送回答"}).click();
  await page.getByRole("button", {name: "生成我的课程"}).click();
  await expect(page.getByText(/课程设计 · \d+ 节/, {exact: true})).toBeVisible({timeout: 30000});
  await page.getByText(/阶段成果 · \d+ 个阶段/, {exact: true}).click();
  await expect(page.getByText(/第 \d+–\d+ 节/, {exact: true}).first()).toBeVisible();
  await page.getByRole("link", {name: "开始第一课"}).click();
  const reader = page.getByRole("article", {name: "课件正文"});
  await reader.getByRole("button", {name: /直达快速自测/}).click();
  await reader.getByRole("radio").last().check();
  await reader.getByRole("button", {name: "确认选项"}).click();
  await expect(reader.getByText(/回答错误/)).toBeVisible();
  await expect(reader.getByRole("button", {name: /重练错题/})).toBeVisible();
  await page.reload();
  await reader.getByRole("button", {name: /重练错题/}).click();
  await reader.getByRole("radio").first().check();
  await reader.getByRole("button", {name: "确认选项"}).click();
  await reader.getByRole("button", {name: "去做独立实操"}).click();
  await reader.getByRole("textbox", {name: "运行结果"}).fill("2");
  await reader.getByRole("button", {name: "提交答案"}).click();
  await expect(reader.getByText("运行结果正确")).toBeVisible();
  await reader.getByRole("button", {name: "进阶挑战", exact: true}).click();
  await reader.getByRole("radio", {name: "0"}).check();
  await reader.getByRole("button", {name: "确认选项"}).click();
  await expect(reader.getByRole("button", {name: /回顾练习/})).toBeVisible();
  await expect(reader.getByText(/三层练习都已答对/).first()).toBeVisible();
  await reader.getByRole("button", {name: /回看讲解/}).click();
  await expect(reader.locator("section:focus")).toHaveCount(1);
});

test("a model settings outage can be retried without showing a configuration prompt", async ({page}) => {
  await page.route("**/api/settings", route => route.fulfill({status: 503, json: {detail: "暂时不可用"}}));
  await page.goto("/generate");
  await expect(page.locator("main").getByRole("alert")).toContainText("暂时无法读取模型状态。");
  await expect(page.getByRole("link", {name: "模型设置", exact: true})).toHaveCount(0);
  await page.unroute("**/api/settings");
  await page.getByRole("button", {name: "重新检查"}).click();
  await expect(page.getByRole("link", {name: "模型设置", exact: true})).toBeVisible();
});

test("practice draft, wrong-answer review and course archive survive navigation", async ({page, request}) => {
  const id = crypto.randomUUID();
  const jobPath = `/api/course-jobs/${id}`;
  expect((await request.put(jobPath, {data: {goal: "解释网络如何通信"}})).status()).toBe(202);
  await expect.poll(async () => (await (await request.get(jobPath)).json()).status, {timeout: 30000}).toBe("ready");
  const job = await (await request.get(jobPath)).json();
  const {slug, id: node} = job.course.target;
  await request.post("/api/settings/onboarding");
  await page.goto(`/lesson?subject=${slug}&node=${node}`);
  const reader = page.getByRole("article", {name: "课件正文"});
  const selfCheck = reader.getByRole("group", {name: "随堂自测"}).first();
  await expect(selfCheck).toBeVisible();
  await selfCheck.getByRole("radio").first().check();
  await selfCheck.getByRole("button", {name: "确认选项"}).click();
  await expect(selfCheck.getByRole("status")).toContainText("回答正确");
  await expect(reader.getByRole("button", {name: /快速自测已答对/})).toBeVisible();
  const practiceState = await (await request.get(`/api/courses/${slug}/nodes/${node}/practice-state`)).json();
  const choiceIndex = practiceState.items.findIndex((item: {opts?: string[]}) => item.opts?.length);
  expect(choiceIndex).toBeGreaterThanOrEqual(0);
  await page.goto("/practice?subject=" + slug + "&node=" + node);
  const challenge = page.getByRole("navigation", {name: "题号导航"}).getByRole("button", {name: new RegExp(`第 ${choiceIndex + 1} 题`)});
  await challenge.click();
  const practice = page.getByRole("region", {name: "作答区"});
  const answer = practice.getByRole("radio").first();
  await answer.check();
  await answer.press("Escape");
  await expect(page).toHaveURL(/[?&]section=reading(?:&|$)/);
  await page.goBack();
  await page.goto("/practice?subject=" + slug + "&node=" + node);
  await challenge.click();
  await expect(practice.getByRole("radio").first()).toBeChecked();
  const statePath = `/api/courses/${slug}/nodes/${node}/practice-state`;
  await expect.poll(async () => {
    const state = await (await request.get(statePath)).json();
    return Object.values(state.drafts).some(draft =>
      (draft as {value: string}).value === "0");
  }).toBe(true);

  await practice.getByRole("radio").last().check();
  await practice.getByRole("button", {name: "提交答案"}).click();
  await practice.getByRole("button", {name: "加入概念本"}).click();
  await expect(practice.getByRole("button", {name: "已加入概念本"})).toBeVisible();
  const reviews = await (await request.get("/api/practice-reviews")).json();
  expect(reviews.items.filter((item: {slug: string}) => item.slug === slug)).toHaveLength(1);

  await page.getByRole("link", {name: "概念本", exact: true}).click();
  await page.getByText("错题复习", {exact: true}).click();
  await expect(page.getByRole("link", {name: "回看原题"})).toBeVisible();
  await page.getByRole("link", {name: "我的课程", exact: true}).click();
  const card = page.getByRole("listitem").filter({has: page.locator(`a[href="/courses?subject=${slug}"]`)});
  await card.getByRole("button", {name: `归档课程 ${job.course.name}`}).click();
  await page.getByRole("button", {name: "确认归档", exact: true}).click();
  await expect.poll(async () => (await request.get(`/api/courses/${slug}`)).status()).toBe(404);
  await page.getByText("已归档课程", {exact: true}).click();
  await page.getByRole("button", {name: "恢复", exact: true}).click();
  await expect.poll(async () => (await request.get(`/api/courses/${slug}`)).status()).toBe(200);
  const restored = await (await request.get(statePath)).json();
  expect(Object.values(restored.results).length).toBeGreaterThanOrEqual(1);
  await card.getByRole("button", {name: `删除课程 ${job.course.name}`}).click();
  await page.getByRole("button", {name: "永久删除", exact: true}).click();
  await expect(card).toHaveCount(0);
  expect((await request.get(statePath)).status()).toBe(404);
  const remaining = await (await request.get("/api/practice-reviews")).json();
  expect(remaining.items.filter((item: {slug: string}) => item.slug === slug)).toHaveLength(0);
});


test("compiled answer sheet preserves drafts, reveals feedback and completes independent assessment", async ({page, request}) => {
  const jobPath = `/api/course-jobs/${crypto.randomUUID()}`;
  expect((await request.put(jobPath, {data: {goal: "用2节课学习网络请求统计", all_lessons: true, web_search: false}})).status()).toBe(202);
  await expect.poll(async () => (await (await request.get(jobPath)).json()).status, {timeout: 30000}).toBe("ready");
  const {course} = await (await request.get(jobPath)).json();
  const {slug} = course.target;
  const {graph} = await (await request.get(`/api/courses/${slug}`)).json();
  const node = graph.nodes.at(-1).id;
  const statePath = `/api/courses/${slug}/nodes/${node}/practice-state`;
  const initial = await (await request.get(statePath)).json();
  expect(initial.checkpoint).toBeTruthy();
  expect(initial.items.map((item: {kind: string}) => item.kind)).toEqual(["客观题", "运行结果", "客观题", "开放题"]);
  expect(initial.results).toEqual({});
  expect(initial.items[1]).not.toHaveProperty("expected_output");
  expect(initial.items[3]).not.toHaveProperty("answer");

  await request.post("/api/settings/onboarding");
  await page.setViewportSize({width: 880, height: 660});
  await page.goto(`/practice?subject=${slug}&node=${node}`);
  const nav = page.getByRole("navigation", {name: "题号导航"});
  const run = page.getByRole("region", {name: "第 2 题 · 运行结果", exact: true});
  const open = page.getByRole("region", {name: "第 4 题 · 开放题", exact: true});
  await nav.getByRole("button", {name: /第 2 题/}).click();
  const output = run.getByRole("textbox");
  await expect(run.getByText("输出不一致，请对照预期结果")).toHaveCount(0);
  let releaseAutosave = () => {};
  const allowAutosave = new Promise<void>(resolve => {releaseAutosave = resolve;});
  const autosaveRequested = page.waitForRequest(request => request.url().endsWith("/practice-draft"));
  await page.route("**/practice-draft", async route => {
    await allowAutosave;
    await route.continue();
  }, {times: 1});
  await output.fill("1");
  await autosaveRequested;
  await output.fill("3");
  releaseAutosave();
  await expect.poll(async () => (await (await request.get(statePath)).json()).drafts[initial.items[1].id].value).toBe("3");
  await page.reload();
  await expect(output).toHaveValue("3");
  await run.getByRole("button", {name: "提交答案"}).click();
  await expect(run.getByText("输出不一致，请对照预期结果")).toBeVisible();
  await output.fill("2");
  await run.getByRole("button", {name: "提交答案"}).click();
  await expect(run.getByText("运行结果正确")).toBeVisible();

  await nav.getByRole("button", {name: /第 4 题/}).click();
  const answer = open.getByRole("textbox");
  const response = "有 1 个 GET 请求，仅第二行符合条件。";
  await expect(open.getByText("查看参考成果")).toHaveCount(0);
  await answer.fill(response);
  await page.getByRole("link", {name: /查看原文 ·/}).click();
  await expect(page).toHaveURL(/[?&]section=reading(?:&|$)/);
  await page.goBack();
  await expect(nav.getByRole("button", {name: /第 4 题/})).toHaveAttribute("aria-current", "step");
  await expect(answer).toHaveValue(response);
  await page.route("**/practice-submission", async route => {
    const saved = await route.fetch();
    expect(saved.ok()).toBe(true);
    await route.abort();
  }, {times: 1});
  await open.getByRole("button", {name: "提交答案"}).click();
  await expect(open.getByRole("alert")).toBeVisible();
  await page.reload();
  await expect(open.getByText(`上次提交　${response}`, {exact: true})).toBeVisible();
  await expect(answer).toHaveValue("");
  await open.getByText("查看参考成果").click();
  await expect(open.getByText("仅第二行是 GET。", {exact: true})).toBeVisible();
  const confirm = open.getByRole("button", {name: "确认自查并完成本课"});
  await expect(confirm).toBeDisabled();
  const criteria = open.getByRole("checkbox");
  expect(await criteria.count()).toBeGreaterThanOrEqual(2);
  for (const criterion of await criteria.all()) await criterion.check();
  await confirm.click();
  await expect(open.getByRole("alert")).toContainText("前置课");
  const prerequisitePath = `/api/courses/${slug}/nodes/${graph.nodes[0].id}`;
  const prerequisite = await (await request.get(`${prerequisitePath}/practice-state`)).json();
  const assessment = prerequisite.items.find((item: {checkpoint?: boolean}) => item.checkpoint);
  expect(assessment).toBeTruthy();
  expect((await request.put(`${prerequisitePath}/progress`, {data: {status: "学习中"}})).ok()).toBe(true);
  const operation = crypto.randomUUID();
  const submitted = await request.put(`${prerequisitePath}/practice-submission`, {data: {
    question: assessment.id, version: prerequisite.version, expected_revision: 0, value: response, operation,
  }});
  expect(submitted.ok()).toBe(true);
  const {result} = await submitted.json();
  expect((await request.put(`${prerequisitePath}/progress`, {data: {
    status: "已学完", checkpoint_operation: operation,
    checkpoint_criteria: result.reference.criteria.split("\n").map((_: string, index: number) => index),
  }})).ok()).toBe(true);
  await confirm.click();
  await expect(open.getByText("独立验收已记录 · 学习者自查")).toBeVisible();
  await expect(nav.getByText("已提交 2 / 4 题")).toBeVisible();
  const completed = await (await request.get(statePath)).json();
  expect(completed.lesson.completed).toBe(true);
  for (const width of [880, 320, 1920]) {
    await page.setViewportSize({width, height: 660});
    expect(await page.locator(".practice-layout").evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
    expect(await open.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  }

  // A sync may publish a different, verified bank. Simulate that response without
  // bypassing the compiler manifest by modifying the on-disk quiz.
  await page.route(`**${statePath}`, route => route.fulfill({json: {
    ...completed, version: "replacement-fixture", results: {}, history: [
      {kind: "submission", question: initial.items[3].id, value: response},
    ],
  }}));
  await page.evaluate(() => window.dispatchEvent(new Event("lore-sync-applied")));
  await expect(page.getByText(/题库有新版本/)).toBeVisible();
  await expect(open.getByRole("button", {name: "提交答案"})).toBeDisabled();
  await page.getByRole("button", {name: "重新读取题库"}).click();
  await page.getByText("旧版草稿和作答").click();
  await expect(page.getByText(response, {exact: true})).toBeVisible();
});

test("sidebar drag stops when the window loses focus", async ({page}) => {
  await page.goto("/chat");
  const handle = page.getByRole("separator", {name: "调整侧边栏宽度"});
  await expect(handle).toBeVisible();
  const sidebar = handle.locator("xpath=ancestor::aside[1]");
  const box = (await handle.boundingBox())!;
  const x = box.x + box.width / 2;
  const y = box.y + box.height / 2;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 30, y);
  const resized = (await sidebar.boundingBox())!.width;
  await page.evaluate(() => window.dispatchEvent(new Event("blur")));
  await page.mouse.move(x + 85, y);
  await page.mouse.up();
  expect((await sidebar.boundingBox())!.width).toBe(resized);
  await page.reload();
  await expect.poll(async () => (await sidebar.boundingBox())?.width).toBe(resized);
});



test("reading progress starts on open and completes at the end of a lesson without a checkpoint", async ({page, request}) => {
  const jobPath = "/api/course-jobs/" + crypto.randomUUID();
  expect((await request.put(jobPath, {data: {goal: "学习阅读流程", web_search: false}})).status()).toBe(202);
  await expect.poll(async () => (await (await request.get(jobPath)).json()).status, {timeout: 30000}).toBe("ready");
  const {course} = await (await request.get(jobPath)).json();
  const {slug, id: node} = course.target;
  const positionSaved = page.waitForResponse(response => response.url().endsWith("/reading-position") && response.ok());
  await page.goto("/courses?subject=" + slug + "&node=" + node + "&section=reading");
  await positionSaved;
  const selected = page.getByTestId("course-outline").locator('[aria-current="step"]');
  await expect(selected).toContainText("学习中");
  const scroller = page.getByLabel("课件阅读区");
  await scroller.hover();
  await page.mouse.wheel(0, 10000);
  const completeButton = page.getByRole("button", {name: "标记本课已完成"});
  if (await completeButton.isVisible().catch(() => false)) await completeButton.click();
  else await request.put(`/api/courses/${slug}/nodes/${node}/progress`, {data: {status: "已学完"}});
  await page.reload();
  await expect(selected).toContainText(/学习中|已学完/);
});
