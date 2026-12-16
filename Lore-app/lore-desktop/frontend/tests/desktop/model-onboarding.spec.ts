import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

test.beforeEach(() => {
  const data = process.env.STUDYMATE_DESKTOP_E2E_DATA;
  if (!data || !path.basename(data).startsWith("studymate-desktop-e2e-")) throw Error("Missing isolated desktop test directory");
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
  await page.getByRole("link", {name: "新对话", exact: true}).click();
  await expect(page.getByTitle("发送", {exact: true})).toBeDisabled();
  await expect(page.getByText("配置模型后即可开始对话 →")).toBeVisible();
  expect(failures).toEqual([]);
});

test("configure explicitly, stream a reply, then disable the provider", async ({page, request}) => {
  await page.goto("/");
  await page.getByRole("link", {name: "配置 AI 接口"}).click();
  await expect(page).toHaveURL(/settings\/providers/);
  const connection = page.getByRole("region", {name: "连接设置"});
  const models = page.getByRole("region", {name: /模型库/});
  await expect(connection).toBeVisible();
  await expect(models).toBeVisible();
  expect((await models.boundingBox())!.x).toBeGreaterThan((await connection.boundingBox())!.x);
  const providers = page.getByRole("complementary", {name: "切换提供商"});
  expect((await providers.boundingBox())!.x).toBeLessThan((await connection.boundingBox())!.x);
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
  await page.getByRole("link", {name: "新对话", exact: true}).click();
  await expect(page).toHaveURL(/\/chat$/);
  await page.getByRole("textbox").fill("请解释什么是函数");
  await page.getByTitle("发送", {exact: true}).click();
  await expect(page.getByText(/这是固定测试回复的第一段/)).toBeVisible();
  await expect(page.getByTitle("停止", {exact: true})).toHaveCount(0);
  await page.getByRole("link", {name: "设置", exact: true}).click();
  await expect(page).toHaveURL(/\/settings\/providers$/);
  await page.getByRole("switch", {name: "停用提供商", exact: true}).click();
  await expect.poll(async () => (await (await request.get("/api/settings")).json()).active.provider_id).toBe("");
  await page.getByRole("link", {name: "新对话", exact: true}).click();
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

test("course workspace keeps the draft and opens the generated lesson from the same workflow", async ({page, request}) => {
  const settings = await (await request.get("/api/settings")).json();
  const provider = settings.providers[0];
  Object.assign(provider, {api_key: "sk-fixture-only", enabled: true, models: [{name: "fixture-course", enabled: true}]});
  settings.active = {provider_id: provider.id, model: "fixture-course"};
  expect((await request.put("/api/settings", {data: settings})).ok()).toBe(true);
  await page.goto("/generate");
  await expect(page).toHaveURL(/courses\?view=create$/);
  const courseNav = page.getByRole("navigation", {name: "课程区"});
  await expect(courseNav.getByRole("link", {name: "AI 开课"})).toHaveAttribute("aria-current", "page");
  const submits: Array<{web_search: boolean}> = [];
  page.on("request", outgoing => {
    if (outgoing.method() === "PUT" && outgoing.url().includes("/api/course-jobs/")) submits.push(outgoing.postDataJSON());
  });
  await page.getByRole("button", {name: "数据分析", exact: true}).click();
  const goal = page.getByRole("textbox", {name: "学习目标", exact: true});
  await expect(goal).toHaveValue("用表格把销售数据做成可读的图表");
  expect(submits).toHaveLength(0);
  const advanced = page.locator("summary").filter({hasText: "高级设置"});
  await advanced.press("Enter");
  await page.getByRole("radio", {name: "零基础", exact: true}).click();
  const search = page.getByRole("checkbox", {name: /联网查资料/});
  await expect(search).toBeChecked();
  await search.uncheck();
  await courseNav.getByRole("link", {name: "课程库"}).click();
  await expect(page.getByRole("region", {name: "课程库"})).toBeVisible();
  await courseNav.getByRole("link", {name: "AI 开课"}).click();
  await expect(goal).toHaveValue("用表格把销售数据做成可读的图表");
  await expect(advanced).toContainText("零基础");
  await advanced.click();
  await expect(page.getByRole("radio", {name: "零基础", exact: true})).toBeChecked();
  await expect(search).not.toBeChecked();
  await page.getByRole("button", {name: "生成我的课程"}).click();
  await expect(page.getByRole("link", {name: "开始第一课"})).toBeVisible({timeout: 30000});
  await expect(page.getByRole("progressbar", {name: "生成进度"})).toHaveAttribute("value", "4");
  await page.getByText("课程设计 · 2 节").click();
  await expect(page.getByText("核心方法", {exact: true})).toBeVisible();
  expect(submits).toHaveLength(1);
  expect(submits[0].web_search).toBe(false);
  await page.getByRole("link", {name: "查看课程路线"}).click();
  await expect(page.getByRole("heading", {name: "网络原理入门"})).toBeVisible();
  await page.getByText("实践环境与资料", {exact: true}).click();
  await expect(page.getByText("浏览器开发者工具的网络面板", {exact: true})).toBeVisible();
  const navigation = page.getByRole("navigation", {name: "课程导航"});
  await navigation.getByRole("link", {name: "路线图谱"}).click();
  await expect(page.getByTestId("course-graph-canvas")).toBeVisible();
  await navigation.getByRole("link", {name: "课程大纲"}).click();
  await page.getByTestId("course-outline").getByRole("link").first().click();
  await expect(page.getByRole("link", {name: "课时概览"})).toHaveAttribute("aria-current", "page");
  await page.reload();
  await expect(page.getByTestId("course-node-detail")).toBeVisible();
  const outline = page.getByTestId("course-outline");
  await page.getByRole("button", {name: "收起大纲"}).click();
  await expect(outline).toBeHidden();
  await page.getByRole("button", {name: "展开大纲"}).click();
  await expect(outline).toBeVisible();
  const outlineBefore = await outline.boundingBox();
  await expect(page.getByRole("button", {name: "保存进度", exact: true})).toHaveCount(0);
  await expect(page.getByRole("textbox", {name: "笔记", exact: true})).toHaveCount(0);
  await page.getByRole("navigation", {name: "课时导航"}).getByRole("link", {name: "课件", exact: true}).click();
  await expect(outline).toBeVisible();
  expect(Math.round((await outline.boundingBox())!.width)).toBe(Math.round(outlineBefore!.width));
  await expect(outline.locator('[aria-current="step"]')).toContainText("学习中");
  await page.getByRole("button", {name: "收起课时目录"}).click();
  await expect(outline).toBeHidden();
  await page.getByRole("button", {name: "展开课时目录"}).click();
  await expect(outline).toBeVisible();
  const flow = page.getByRole("region", {name: "一次浏览器请求的流程"});
  await expect(flow).toBeVisible();
  await expect(flow.locator("polyline")).toHaveCount(6);
  await expect(flow.locator("[data-kind=decision]").first()).toContainText("有可用缓存？");
  await page.getByText("查看文字流程", {exact: true}).click();
  await expect(page.getByText("有 → 浏览器收到响应", {exact: true})).toBeVisible();
  await expect(page.getByText("超时重试 → 向服务器发起请求", {exact: true})).toBeVisible();
  const viewport = page.viewportSize()!;
  await page.setViewportSize({width: 340, height: 670});
  await expect(flow).toBeVisible();
  expect(await flow.evaluate(region => region.scrollWidth > region.clientWidth)).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(340);
  await page.setViewportSize(viewport);
  await expect(page.getByRole("button", {name: "标记本课学完"})).toHaveCount(0);
  await page.getByRole("link", {name: "开始独立验收", exact: true}).click();
  const answer = page.getByRole("region", {name: "作答区"});
  await expect(answer.getByText("查看参考成果")).toHaveCount(0);
  await answer.getByRole("textbox", {name: /第 . 题答案/}).fill("先查看客户端有没有发出请求，再看服务器是否收到。");
  await answer.getByRole("button", {name: "提交答案"}).click();
  const selfCheck = answer.getByRole("checkbox");
  await selfCheck.first().check();
  await expect(answer.getByRole("button", {name: "确认自查并完成本课"})).toBeDisabled();
  await selfCheck.last().check();
  await answer.getByRole("button", {name: "确认自查并完成本课"}).click();
  await expect(answer.getByText("独立验收已记录 · 学习者自查")).toBeVisible();
  await page.getByRole("navigation", {name: "课时导航"}).getByRole("link", {name: "返回原文", exact: true}).click();
  await expect(page.getByText("本课已完成", {exact: true})).toBeVisible();
  await page.getByRole("link", {name: "继续下一课", exact: true}).click();
  await expect(page).toHaveURL(/courses\?subject=.*&node=demo.core$/);
  const lessonTabs = page.getByRole("navigation", {name: "课时导航"});
  await expect(lessonTabs.getByRole("link", {name: "课件", exact: true})).toHaveCount(0);
  await page.getByRole("button", {name: "准备这节课"}).click();
  await expect(lessonTabs.getByRole("link", {name: "课件", exact: true})).toBeVisible();
  await lessonTabs.getByRole("link", {name: "课件", exact: true}).click();
  await expect(page).toHaveURL(/courses\?subject=.*&node=demo.core&section=reading$/);
  await expect(page.locator(".lesson-flow")).toHaveCount(0);
  await expect(page.getByRole("link", {name: "开始独立验收", exact: true})).toBeVisible();
  await page.getByRole("link", {name: "开始独立验收", exact: true}).click();
  await expect(page.getByText("展开实操任务与自查说明", {exact: true})).toBeVisible();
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
  const started = page.waitForResponse(response =>
    response.request().method() === "PUT" && response.url().includes("/api/course-jobs/"));
  await page.getByRole("button", {name: "生成全部课时"}).click();
  const submitted = await started;
  expect(submitted.ok()).toBe(true);
  const job = await submitted.json();
  expect(job.model.model).toBe("fixture-course");
  await expect(page.getByRole("status").filter({hasText: "全课 2 节已准备好"})).toBeVisible({timeout: 30000});
  await expect(page.getByRole("progressbar", {name: "已完成 2/2 节"})).toHaveAttribute("value", "2");
  expect((await (await request.get("/api/settings")).json()).active.model).toBe("fixture-default");
});

test("a model settings outage can be retried without showing a configuration prompt", async ({page}) => {
  await page.route("**/api/settings", route => route.fulfill({status: 503, json: {detail: "暂时不可用"}}));
  await page.goto("/courses?view=create");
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
  await page.goto("/practice?subject=" + slug + "&node=" + node);
  const practice = page.getByRole("region", {name: "作答区"});
  const answer = practice.getByRole("radio").first();
  await answer.check();
  await answer.press("Escape");
  await expect(page).toHaveURL(/[?&]section=reading(?:&|$)/);
  await page.goBack();
  await page.goto("/practice?subject=" + slug + "&node=" + node);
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
  expect(Object.values(restored.results)).toHaveLength(1);
  await card.getByRole("button", {name: `删除课程 ${job.course.name}`}).click();
  await page.getByRole("button", {name: "永久删除", exact: true}).click();
  await expect(card).toHaveCount(0);
  expect((await request.get(statePath)).status()).toBe(404);
  const remaining = await (await request.get("/api/practice-reviews")).json();
  expect(remaining.items.filter((item: {slug: string}) => item.slug === slug)).toHaveLength(0);
});


test("answer sheet keeps question types, locks predictions and reveals feedback on submission", async ({page, request}) => {
  const jobPath = `/api/course-jobs/${crypto.randomUUID()}`;
  expect((await request.put(jobPath, {data: {goal: "理解整数除法"}})).status()).toBe(202);
  await expect.poll(async () => (await (await request.get(jobPath)).json()).status, {timeout: 30000}).toBe("ready");
  const {course} = await (await request.get(jobPath)).json();
  const {slug, id: node} = course.target;
  const data = process.env.STUDYMATE_DESKTOP_E2E_DATA;
  if (!data || !path.basename(data).startsWith("studymate-desktop-e2e-") || !/^course-[a-f0-9]+$/.test(slug)) {
    throw Error("Expected an isolated lesson fixture");
  }
  const lessons = path.join(data, "local", "workspace", ".learning", "subjects", slug, "lessons");
  const quiz = fs.readdirSync(lessons).find(file => file.endsWith(`-${node}.quiz.json`));
  if (!quiz) throw Error("No fixture quiz returned for the generated lesson");
  const quizPath = path.join(lessons, quiz);
  const bank = JSON.parse(fs.readFileSync(quizPath, "utf8"));
  const key = Object.keys(bank)[0];
  bank[key].push(
    {kind: "预测验证", q: "用下面的表达式预测整数除法结果。\n\n```cpp\n13 / 5\n```",
      "预测": "整数商是 2。", "比对": "与实际输出对照，说明小数部分的处理。"},
    {kind: "开放题", q: "为什么两个整数相除会舍去小数部分？",
      answer: "整数除法的结果仍是整数。", criteria: "说明运算数的类型"},
  );
  fs.writeFileSync(quizPath, JSON.stringify(bank));

  await request.post("/api/settings/onboarding");
  await page.setViewportSize({width: 880, height: 660});
  await page.goto(`/practice?subject=${slug}&node=${node}`);
  const nav = page.getByRole("navigation", {name: "题号导航"});
  const choice = page.getByLabel("第 1 题 · 客观题", {exact: true});
  const prediction = page.getByLabel("第 2 题 · 预测验证", {exact: true});
  const open = page.getByLabel("第 3 题 · 开放题", {exact: true});
  await expect(choice).toBeVisible();
  await nav.getByRole("button", {name: /第 2 题/}).click();
  await expect(prediction.locator("pre")).toHaveText("13 / 5");
  await expect(prediction.getByText("整数商是 2。")).toBeHidden();
  await expect(prediction.getByLabel("2. 实测结果")).toBeHidden();
  let releaseAutosave = () => {};
  const allowAutosave = new Promise<void>(resolve => {releaseAutosave = resolve;});
  const autosaveRequested = page.waitForRequest(request => request.url().endsWith("/practice-draft"));
  await page.route("**/practice-draft", async route => {
    await allowAutosave;
    await route.continue();
  }, {times: 1});
  await prediction.getByLabel("1. 预测结果").fill("我预测会显示 2");
  await autosaveRequested;
  await prediction.getByRole("button", {name: "锁定预测"}).click();
  releaseAutosave();
  await expect(prediction.getByText("预测已锁定", {exact: true})).toBeVisible();
  await expect(prediction.getByLabel("1. 预测结果")).toBeDisabled();
  await page.reload();
  await expect(prediction).toBeVisible();
  await expect(prediction.getByLabel("1. 预测结果")).toHaveValue("我预测会显示 2");
  await expect(prediction.getByRole("button", {name: "提交答案"})).toBeDisabled();
  await prediction.getByLabel("2. 实测结果").fill("运行后显示 2");
  await prediction.getByLabel("3. 对照与解释").fill("与预测相同，整数结果会舍去小数部分。");
  await prediction.getByRole("button", {name: "提交答案"}).click();
  await expect(prediction.getByText("整数商是 2。")).toBeVisible();
  await prediction.getByRole("button", {name: "需要复习"}).click();
  await prediction.getByRole("button", {name: "加入概念本"}).click();
  await expect(prediction.getByRole("button", {name: "已加入概念本"})).toBeVisible();

  await nav.getByRole("button", {name: /第 3 题/}).click();
  const answer = open.getByLabel("第 3 题答案");
  await answer.fill("因为两个运算数和运算结果是整数。");
  await page.getByRole("link", {name: /查看原文 ·/}).click();
  await expect(page).toHaveURL(/[?&]section=reading(?:&|$)/);
  await page.goBack();
  await expect(nav.getByRole("button", {name: /第 3 题/})).toHaveAttribute("aria-current", "step");
  await expect(answer).toHaveValue("因为两个运算数和运算结果是整数。");
  await page.route("**/practice-submission", async route => {
    const saved = await route.fetch();
    expect(saved.ok()).toBe(true);
    await route.abort();
  }, {times: 1});
  await open.getByRole("button", {name: "提交答案"}).click();
  await expect(open.getByRole("alert")).toBeVisible();
  await page.reload();
  await expect(open.getByText(/上次提交.*因为两个运算数和运算结果是整数/)).toBeVisible();
  await expect(answer).toHaveValue("");
  await open.getByText("参考答案与评分要点").click();
  await expect(open.getByText("整数除法的结果仍是整数。")).toBeVisible();
  await expect(nav.getByText("已提交 2 / 4 题")).toBeVisible();
  bank[key][2].q = "更新后的整数除法题";
  fs.writeFileSync(quizPath, JSON.stringify(bank));
  await page.evaluate(() => window.dispatchEvent(new Event("studymate-sync-applied")));
  await expect(page.getByText(/题库有新版本/)).toBeVisible();
  await expect(open.getByRole("button", {name: "提交答案"})).toBeDisabled();
  await page.getByRole("button", {name: "重新读取题库"}).click();
  await page.getByText("旧版草稿和作答").click();
  await expect(page.getByText("因为两个运算数和运算结果是整数。", {exact: true})).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(880);
});

test("sidebar drag stops when the window loses focus", async ({page}) => {
  await page.goto("/");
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
  const data = process.env.STUDYMATE_DESKTOP_E2E_DATA;
  if (!data || !path.basename(data).startsWith("studymate-desktop-e2e-") || !/^course-[a-f0-9]+$/.test(slug)) {
    throw Error("Expected an isolated lesson fixture");
  }
  const outline = path.join(data, "local", "workspace", ".learning", "subjects", slug, "curriculum.yaml");
  const source = fs.readFileSync(outline, "utf8");
  const legacy = source.replace(/  practice: 独立任务[^\r\n]+/, "  practice: 阅读复习");
  expect(legacy).not.toBe(source);
  fs.writeFileSync(outline, legacy);
  const positionSaved = page.waitForResponse(response => response.url().endsWith("/reading-position") && response.ok());
  await page.goto("/courses?subject=" + slug + "&node=" + node + "&section=reading");
  await positionSaved;
  const selected = page.getByTestId("course-outline").locator('[aria-current="step"]');
  await expect(selected).toContainText("学习中");
  const scroller = page.getByLabel("课件阅读区");
  await scroller.hover();
  await page.mouse.wheel(0, 10000);
  await expect(selected).toContainText("已学完");
  await page.reload();
  await expect(selected).toContainText("已学完");
});
