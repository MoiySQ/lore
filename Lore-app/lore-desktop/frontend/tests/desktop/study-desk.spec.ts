import {expect, test} from "@playwright/test";

const courses = [
  {name: "计算机网络基础", goal: "从零理解网络分层与协议", status: "进行中", node_done: 5},
  {name: "数据分析入门", goal: "用 Python 分析真实数据", status: "暂停", node_done: 2},
  {name: "旅行英语", goal: "熟悉出行中的日常表达", status: "已完成", node_done: 8},
].map((course, index) => ({...course, slug: `desk-${index}`, node_total: 8}));

test.beforeEach(async ({page}) => {
  await page.route("**/api/courses", route => route.fulfill({json: courses}));
  await page.route("**/api/course-jobs", route => route.fulfill({json: null}));
});

test("首页在深色墨绿主题和窄窗下保持课程和进度可读", async ({page}) => {
  await page.addInitScript(() => {
    localStorage.setItem("lore-palette", "green");
    localStorage.setItem("lore-theme", "dark");
  });
  const course = {...courses[0], name: "ComputerNetworking".repeat(4)};
  await page.route("**/api/home/today*", route => route.fulfill({json: {
    course, courses: [course, courses[2]], model_ready: true, lessons_read: 15, review_due: 0,
    lesson: {id: "intro", title: "网络分层", status: "学习中"},
    recommendation: {availability: {state: "ready"}},
  }}));
  await page.goto("/");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.locator("html")).toHaveAttribute("data-palette", "green");
  const overview = page.getByRole("complementary", {name: "学习概览"});
  await expect(overview).toContainText(/我的课程3\s*门/);
  await expect(overview).toContainText(/累计已读15\s*节/);
  const progress = page.getByRole("region", {name: "继续学习"}).getByRole("progressbar");
  await expect(progress).toHaveAttribute("value", "5");
  for (const width of [1280, 760, 320]) {
    await page.setViewportSize({width, height: 760});
    await expect(page.getByRole("link", {name: "继续上次学习"})).toBeVisible();
    await expect(progress).toBeVisible();
    await expect.poll(() => page.locator(".today-shell, .today-focus, .home-course-row")
      .evaluateAll(els => els.every(el => el.scrollWidth <= el.clientWidth))).toBe(true);
  }
});

test("课程库支持按目标和状态组合筛选、清空条件与切换开课", async ({page}) => {
  await page.goto("/courses");
  const cards = page.locator(".library-book");
  const search = page.getByRole("searchbox", {name: "搜索课程"});
  await expect(cards).toHaveCount(3);
  await page.getByRole("button", {name: "卡片", exact: true}).click();
  await expect(page.locator(".course-library-grid")).toHaveAttribute("data-layout", "cards");
  await page.getByRole("button", {name: "列表", exact: true}).click();
  await expect(page.locator(".course-library-grid")).toHaveAttribute("data-layout", "list");
  await search.fill(" python ");
  await expect(cards).toHaveCount(1);
  await expect(cards).toContainText("数据分析入门");
  await page.getByRole("button", {name: "进行中", exact: true}).click();
  await page.getByRole("button", {name: "清除筛选"}).click();
  await expect(search).toHaveValue("");
  await expect(cards).toHaveCount(3);
  await page.getByRole("button", {name: "已完成", exact: true}).click();
  await expect(cards).toHaveCount(1);
  await expect(cards).toContainText("旅行英语");
  await expect(page.getByRole("navigation", {name: "课程区"})).toHaveCount(0);
  await page.getByRole("link", {name: "新建课程"}).click();
  await expect(page).toHaveURL(/\/generate$/);
  await expect(page.getByRole("heading", {name: "AI 开课", exact: true})).toBeVisible();
  await expect(page.getByRole("link", {name: "AI 开课", exact: true})).toHaveAttribute("aria-current", "page");
  await expect(search).toHaveCount(0);
});

test("主导航只保留对话入口，课程卡片筛选后保持尺寸", async ({page}) => {
  await page.setViewportSize({width: 1920, height: 1080});
  await page.goto("/chat");
  const nav = page.getByRole("navigation", {name: "主导航"});
  await expect(nav.getByRole("link", {name: "对话", exact: true})).toHaveAttribute("aria-current", "page");
  await expect(nav.getByRole("button", {name: /侧边栏/})).toHaveCount(0);
  await expect(page.getByTestId("chat-topbar").getByRole("button", {name: "新建会话"})).toBeVisible();
  await nav.getByRole("link", {name: "我的课程"}).click();
  await page.getByRole("button", {name: "卡片", exact: true}).click();
  const cards = page.locator(".library-book");
  await expect(cards).toHaveCount(3);
  const width = (await cards.first().boundingBox())!.width;
  await page.getByRole("searchbox", {name: "搜索课程"}).fill("Python");
  await expect(cards).toHaveCount(1);
  expect((await cards.first().boundingBox())!.width).toBeCloseTo(width, 0);
  for (const layout of ["卡片", "列表"]) {
    await page.getByRole("button", {name: layout, exact: true}).click();
    for (const size of [880, 520, 320]) {
      await page.setViewportSize({width: size, height: 600});
      await expect.poll(() => page.locator(".courses-desk, .library-tools, .library-book, .library-course-link")
        .evaluateAll(els => els.every(el => el.scrollWidth <= el.clientWidth))).toBe(true);
      const status = (await cards.locator(".library-course-status").boundingBox())!;
      const progress = (await cards.locator(".library-course-progress").boundingBox())!;
      expect(status.x + status.width <= progress.x + 1 || status.y + status.height <= progress.y + 1).toBe(true);
    }
  }
});

test("切换主导航时保留活动会话，新建按钮才进入空白会话", async ({page, request}) => {
  const title = "保留当前会话";
  const created = await request.post("/api/sessions", {data: {title}});
  expect(created.ok()).toBeTruthy();
  await page.setViewportSize({width: 1280, height: 720});
  await page.goto("/chat");
  const sidebar = page.getByRole("complementary", {name: "会话列表"});
  await sidebar.getByRole("button", {name: title, exact: true}).click();
  await expect(page.getByTestId("chat-title")).toHaveText(title);
  const nav = page.getByRole("navigation", {name: "主导航"});
  await nav.getByRole("link", {name: "我的课程"}).click();
  await expect(page).toHaveURL(/\/courses$/);
  await nav.getByRole("link", {name: "对话", exact: true}).click();
  await expect(page.getByTestId("chat-title")).toHaveText(title);
  await expect(sidebar.getByRole("button", {name: title, exact: true})).toHaveAttribute("aria-current", "page");
  await page.getByRole("button", {name: "新建会话"}).click();
  await expect(page.getByTestId("chat-title")).toHaveText("新的对话");
  await expect(sidebar.getByRole("button", {name: title, exact: true})).not.toHaveAttribute("aria-current", "page");
});

test("课程总览在窄窗收起大纲后使用完整正文空间", async ({page}) => {
  const name = "ComputerNetworking".repeat(5);
  const nodes = ["网络分层", "TransmissionControlProtocol".repeat(3), "实践与验收"].map((title, index) =>
    ({id: `unit${index}`, index: index + 1, title, status: "未开始", kind: "概念"}));
  await page.route("**/api/courses/resize-demo*", route => route.fulfill({json: {
    subject: {slug: "resize-demo", name, status: "进行中", goal: "理解网络分层与协议的基本原理"},
    graph: {nodes, edges: []},
  }}));
  await page.setViewportSize({width: 1920, height: 1080});
  await page.goto("/courses?subject=resize-demo");
  await expect(page.getByRole("heading", {name, exact: true})).toHaveAttribute("title", name);
  const overview = page.locator(".course-overview");
  const outline = page.getByRole("region", {name: "课程大纲"});
  const layout = page.locator(".course-learning-layout");
  for (const size of [1920, 880, 520, 320]) {
    await page.setViewportSize({width: size, height: 620});
    await expect(outline).toBeVisible();
    await expect.poll(() => page.locator(".course-route-header, .course-route-controls, .course-learning-route, .course-overview")
      .evaluateAll(els => els.every(el => el.scrollWidth <= el.clientWidth))).toBe(true);
    await page.getByRole("button", {name: "收起大纲"}).click();
    await expect(outline).not.toBeVisible();
    await expect.poll(async () => (await overview.boundingBox())!.width).toBeCloseTo((await layout.boundingBox())!.width, 0);
    await expect.poll(async () => (await overview.boundingBox())!.height).toBeCloseTo((await layout.boundingBox())!.height, 0);
    await page.getByRole("button", {name: "展开大纲"}).click();
  }
});

test("旧开课链接直接打开独立页面，窄窗下可用主导航切换", async ({page}) => {
  await page.setViewportSize({width: 320, height: 480});
  for (const oldPath of ["/chat?view=create", "/courses?view=create"]) {
    await page.goto(oldPath);
    await expect(page).toHaveURL(/\/generate$/);
    await expect(page.getByRole("textbox", {name: "学习目标"})).toBeVisible();
    await expect(page.getByTestId("composer")).toHaveCount(0);
    await expect(page.getByRole("region", {name: "课程库"})).toHaveCount(0);
  }
  const nav = page.getByRole("navigation", {name: "主导航"});
  await expect(nav.getByRole("link", {name: "AI 开课"})).toHaveAttribute("aria-current", "page");
  await expect(page.getByRole("link", {name: "设置", exact: true})).toBeInViewport({ratio: 1});
  await nav.getByRole("link", {name: "我的课程"}).click();
  await expect(page).toHaveURL(/\/courses$/);
  await nav.getByRole("link", {name: "AI 开课"}).click();
  await expect(page).toHaveURL(/\/generate$/);
});

test("快捷提问只填入草稿，窄窗仍能使用输入区", async ({page, request}) => {
  const settings = await (await request.get("/api/settings")).json();
  const provider = settings.providers[0];
  const name = "fixture-desktop-long-model-name";
  Object.assign(provider, {enabled: true, has_key: true, models: [
    {name, enabled: true, reasoning: {enabled: true, variants: ["medium", "high"], default_variant: "medium"}},
  ]});
  settings.active = {provider_id: provider.id, model: name};
  await page.route("**/api/settings", route => route.fulfill({json: settings}));
  await page.setViewportSize({width: 320, height: 600});
  await page.goto("/chat");
  await page.getByRole("button", {name: "来一道练习"}).click();
  const composer = page.getByTestId("composer");
  await expect(composer.locator("textarea")).toHaveValue("请出一道适合我当前进度的练习题。");
  await expect(page.getByTestId("chat-messages")).toBeEmpty();
  await expect(composer.getByRole("button", {name: "用这条消息开课"})).toBeInViewport({ratio: 1});
  await expect(composer.getByTitle("发送", {exact: true})).toBeInViewport({ratio: 1});
  await expect(composer).toBeInViewport({ratio: 1});
  expect(await composer.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  await composer.getByTitle("切换推理档位").click();
  await expect(page.getByTestId("reasoning-variant-menu")).toBeInViewport({ratio: 1});
});
