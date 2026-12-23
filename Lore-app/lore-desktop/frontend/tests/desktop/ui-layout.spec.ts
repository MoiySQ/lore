import {expect, test, type APIRequestContext, type Page} from "@playwright/test";

const desktopViewports = [
  {width: 1920, height: 1080},
  {width: 2240, height: 1400},
  {width: 2560, height: 1440},
  {width: 2880, height: 1620},
];

async function mockCourseModel(page: Page, request: APIRequestContext) {
  const settings = await (await request.get("/api/settings")).json();
  const provider = settings.providers[0];
  Object.assign(provider, {enabled: true, has_key: true, models: [{name: "fixture", enabled: true}]});
  settings.active = {provider_id: provider.id, model: "fixture"};
  await page.route("**/api/settings", route => route.fulfill({json: settings}));
  await page.route("**/api/course-jobs", route => route.fulfill({json: null}));
}

for (const viewport of desktopViewports) {
  test(`desktop ${viewport.width}×${viewport.height} keeps main actions visible and navigation aligned`, async ({page, request}) => {
    await page.setViewportSize(viewport);
    await mockCourseModel(page, request);
    const courses = ["计算机网络基础", "数据分析入门", "旅行英语"].map((name, i) => ({
      name, slug: `demo-${i}`, node_done: i + 1, node_total: 8, status: "进行中",
    }));
    await page.route("**/api/courses", route => route.fulfill({json: courses}));
    await page.route("**/api/home/today*", route => route.fulfill({json: {
      model_ready: true, courses, course: courses[0], lessons_read: 6,
      lesson: {id: "intro", title: "网络分层", status: "学习中"},
      recommendation: {availability: {state: "ready"}},
    }}));
    const fits = async (selector: string) => {
      const panel = page.locator(selector);
      await expect(panel).toBeVisible();
      expect(await panel.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
    };
    await page.goto("/");
    await expect(page.getByRole("link", {name: "继续上次学习"})).toBeInViewport({ratio: 1});
    await fits(".today-shell");
    await expect(page.locator('.today-shell svg:not([aria-hidden="true"])')).toHaveCount(0);
    await page.getByRole("link", {name: "打开课程库"}).click();
    await expect(page.locator(".course-library-grid li")).toHaveCount(3);
    await fits(".course-library-grid");
    const nav = page.getByRole("navigation", {name: "主导航"});
    const create = nav.getByRole("link", {name: "AI 开课"});
    await expect(nav.getByRole("link", {name: "我的课程"})).toHaveAttribute("aria-current", "page");
    const before = await create.boundingBox();
    await create.click();
    await expect(page.getByLabel("课程生成模型")).toBeEnabled();
    await expect(create).toHaveAttribute("aria-current", "page");
    expect(await create.boundingBox()).toEqual(before);
    await page.getByRole("button", {name: "旅行英语"}).click();
    await expect(page.getByRole("button", {name: "发送目标"})).toBeInViewport({ratio: 1});
    await expect(page.locator("#course-search-description")).toBeInViewport({ratio: 1});
    await fits(".course-assistant");
    const fields = page.locator(".course-fields select");
    await expect(fields).toHaveCount(2);
    await expect(page.getByLabel("课程深度")).toHaveCount(0);
    await expect(page.getByText("需求摘要", {exact: true})).toHaveCount(0);
    expect(await fields.evaluateAll(els => new Set(els.map(el => el.getBoundingClientRect().left)).size)).toBe(1);
    const studio = page.getByRole("navigation", {name: "AI 开课导航"});
    const task = studio.getByRole("link", {name: "开课任务"});
    await task.click();
    await expect(task).toHaveAttribute("aria-current", "page");
    await expect(page.getByRole("heading", {name: "暂无开课任务"})).toBeVisible();
    await expect(page.getByLabel("学习目标", {exact: true})).toHaveCount(0);
    await page.getByRole("link", {name: "去设计课程"}).click();
    await expect(studio.getByRole("link", {name: "课程设计助手"})).toHaveAttribute("aria-current", "page");
    await expect(page.getByRole("textbox", {name: "学习目标"})).toHaveValue("用英语独立完成问路、点餐和入住");
    await expect(page.getByRole("button", {name: "发送目标"})).toBeInViewport({ratio: 1});
    await page.goto("/settings/providers");
    await expect(page.getByRole("button", {name: "添加提供商"})).toBeInViewport({ratio: 1});
    await fits(".provider-layout");
    const settingsNav = (await page.getByRole("navigation", {name: "设置导航"}).boundingBox())!;
    const providers = (await page.locator(".provider-layout").boundingBox())!;
    expect(settingsNav.x + settingsNav.width).toBeLessThan(providers.x);
    const providerColumns = await page.locator(".provider-layout").evaluate(el =>
      getComputedStyle(el).gridTemplateColumns.split(" ").length);
    expect(providerColumns).toBe(2);
    await expect(page.getByLabel("API 格式")).toBeInViewport({ratio: 1});
    await expect(page.getByRole("button", {name: "添加模型", exact: true})).toBeInViewport({ratio: 1});
    const names = page.locator(".provider-item .truncate");
    await expect(names.first()).toBeVisible();
    expect(await names.evaluateAll(items => items.every(el => el.scrollWidth <= el.clientWidth))).toBe(true);
  });
}

test("a current lesson stays primary when setup is pending and progress needs a retry", async ({page}) => {
  await page.route("**/api/runtime", route => route.fulfill({json: {shared: true, desktop: true, ai_setup_completed: false}}));
  // A previous test's course list can otherwise refresh progress before the retry click.
  await page.route("**/api/courses", route => route.fulfill({json: []}));
  await page.route("**/api/course-jobs", route => route.fulfill({json: null}));
  await page.route("**/api/home/today*", route => route.fulfill({json: {
    model_ready: false, course: {slug: "demo", name: "网络原理入门"},
    lesson: {id: "intro", title: "网络分层", status: "学习中"},
    recommendation: {availability: {state: "ready"}},
  }}));
  let offline = true;
  await page.route("**/api/home/today*", route => offline ? route.fulfill({status: 503, body: "offline"}) : route.fallback());
  await page.goto("/");
  const focus = page.getByRole("region", {name: "继续学习"});
  await expect(focus.getByRole("alert")).toContainText("暂时无法读取学习进度");
  offline = false;
  await focus.getByRole("button", {name: "重试"}).click();
  await expect(focus.getByRole("link", {name: "继续上次学习"})).toHaveAttribute("href", /subject=demo.*node=intro.*section=reading/);
  await expect(page.getByRole("complementary", {name: "学习概览"}).getByRole("link", {name: "配置 AI 接口"})).toBeVisible();
});

test("compact navigation overlays the page and returns focus on Escape", async ({page}) => {
  await page.setViewportSize({width: 320, height: 600});
  await page.goto("/chat");
  const expand = page.getByRole("button", {name: "展开侧边栏"});
  const sidebar = page.locator(".app-sidebar");
  await expect(expand).toBeVisible();
  const content = await page.locator("main").boundingBox();
  await expand.press("Enter");
  await expect(page.getByRole("button", {name: "折叠侧边栏"})).toBeFocused();
  expect(await sidebar.evaluate(el => el.clientWidth > 150 && el.scrollWidth <= el.clientWidth)).toBe(true);
  expect(await page.locator("main").boundingBox()).toEqual(content);
  await page.keyboard.press("Escape");
  await expect(expand).toBeFocused();
  await expand.click();
  await page.getByRole("navigation", {name: "主导航"}).getByRole("link", {name: "我的课程"}).click();
  await expect(page).toHaveURL(/\/courses$/);
  await expect(sidebar).toHaveCount(0);
});

test("a long archived name leaves both actions and the confirmation visible", async ({page}) => {
  await page.setViewportSize({width: 320, height: 600});
  const name = "DataScienceProject".repeat(5);
  await page.route("**/api/course-archive", route => route.fulfill({
    json: {items: [{id: "archive-1", slug: "sample", name, archived_at: "2026-01-01"}]},
  }));
  await page.goto("/courses");
  await page.getByText("已归档课程", {exact: true}).click();
  const archive = page.locator("details").filter({hasText: name});
  const remove = archive.getByRole("button", {name: /删除归档课程/});
  await expect(remove).toBeVisible();
  expect(await archive.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  await remove.click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("button", {name: "取消"})).toBeFocused();
  await expect(dialog.getByRole("button", {name: "永久删除"})).toBeInViewport({ratio: 1});
  expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  await page.keyboard.press("Escape");
  await expect(remove).toBeFocused();
});

test("the appearance preview fits its container and has no inert tab stops", async ({page}) => {
  await page.goto("/settings/theme");
  const preview = page.locator(".theme-preview-body");
  const settings = page.getByRole("navigation", {name: "设置导航"});
  for (const width of [880, 360, 320]) {
    await page.setViewportSize({width, height: 600});
    await expect(preview).toBeVisible();
    await expect(preview.locator("button, a, [tabindex]")).toHaveCount(0);
    await expect.poll(() => preview.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
    await expect(preview.locator(".theme-preview-nav")).toBeVisible({visible: width === 880});
    await expect(settings.getByRole("link", {name: "模型提供商"})).toBeVisible();
    await expect(settings.getByRole("link", {name: "关于"})).toBeVisible();
    expect(await settings.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  }
  const appearance = settings.getByRole("link", {name: "外观与主题"});
  await expect(appearance).toHaveAttribute("aria-current", "page");
  await settings.getByRole("link", {name: "关于"}).click();
  await expect(page).toHaveURL(/\/settings\/about$/);
  await page.goBack();
  await expect(appearance).toHaveAttribute("aria-current", "page");
  await page.setViewportSize(desktopViewports[3]);
  await expect(page.getByRole("navigation", {name: "设置导航"}).getByRole("link", {name: "外观与主题"}))
    .toHaveAttribute("aria-current", "page");
});

test("the smallest desktop window keeps the course action and search disclosure in view", async ({page, request}) => {
  await mockCourseModel(page, request);
  await page.setViewportSize({width: 880, height: 600});
  await page.goto("/generate");
  await expect(page.getByLabel("课程生成模型")).toBeEnabled();
  const submit = page.getByRole("button", {name: "发送目标"});
  await expect(submit).toBeDisabled();
  await expect(submit).toBeInViewport({ratio: 1});
  await expect(page.locator("#course-search-description")).toBeInViewport({ratio: 1});
  await page.getByRole("button", {name: "旅行英语"}).click();
  await expect(submit).toBeEnabled();
  await page.getByLabel("生成范围").selectOption("all");
  await expect(submit).toBeInViewport({ratio: 1});
  await page.setViewportSize({width: 320, height: 480});
  await expect(page.getByLabel("课程深度")).toHaveCount(0);
  await expect(page.getByLabel("生成范围")).toHaveValue("all");
  for (const selector of [".course-assistant", ".course-fields", ".course-studio-nav"]) {
    expect(await page.locator(selector).evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  }
  await page.getByRole("link", {name: "开课任务"}).click();
  await expect(page).toHaveURL(/\/generate\?view=task$/);
  await page.reload();
  await expect(page.getByRole("heading", {name: "暂无开课任务"})).toBeVisible();
});

test("course mind map fits after resize and respects manual zoom until reset", async ({page}) => {
  await page.emulateMedia({reducedMotion: "reduce"});
  const nodes = ["基础概念", "动手练习", "综合应用"].map((title, index) =>
    ({id: `unit${index}`, index: index + 1, title, status: "未开始", kind: "概念"}));
  const edges = nodes.slice(1).map((node, index) => ({from: nodes[index].id, to: node.id}));
  await page.route("**/api/courses/resize-demo*", route => route.fulfill({json: {
    subject: {slug: "resize-demo", name: "图谱适配", status: "进行中"},
    goal: "用思维导图理解课程路线",
    graph: {nodes, edges},
    coherence: {milestones: [
      {id: "stage-1", index: 1, deliverable: "完成基础练习", lesson_ids: ["unit0", "unit1", "unit2"]},
    ]},
  }}));
  const large = desktopViewports[3];
  const small = {width: 880, height: 600};
  await page.setViewportSize(large);
  await page.goto("/courses?subject=resize-demo&view=graph");
  const canvas = page.getByTestId("course-graph-canvas");
  await expect(page.getByTestId("mindmap-root")).toBeVisible();
  await expect(page.getByTestId("mindmap-stage-stage-1")).toBeVisible();
  for (const id of ["unit0", "unit1", "unit2"]) {
    await expect(page.getByTestId(`graph-node-${id}`)).toBeVisible();
  }
  // 读取 DOM 节点的实际包围盒，检查自适应缩放后的最小留白与缩放比。
  const viewport = () => canvas.evaluate(element => {
    const world = element.querySelector('[data-testid="mindmap-world"]') as HTMLElement;
    const matrix = new DOMMatrix(getComputedStyle(world).transform);
    const box = element.getBoundingClientRect();
    const rects = Array.from(element.querySelectorAll('[data-mindmap-node="true"]'))
      .map(node => node.getBoundingClientRect());
    const inset = Math.min(...rects.map(rect => Math.min(
      rect.left - box.left, rect.top - box.top, box.right - rect.right, box.bottom - rect.bottom,
    )));
    return {
      zoom: matrix.a, inset,
      containerWidth: element.clientWidth, containerHeight: element.clientHeight,
    };
  });
  // ResizeObserver 更新尺寸后会重新适配视口；等待节点落进画布且缩放不超过上限。
  const withinCanvas = () => expect.poll(async () => {
    const value = await viewport();
    return value.inset >= 26 && value.zoom <= 1.1001;
  }).toBe(true);
  await withinCanvas();
  const original = await viewport();
  for (const size of [{width: 1280, height: 760}, ...desktopViewports]) {
    await page.setViewportSize(size);
    await page.waitForTimeout(150);
    await withinCanvas();
  }
  await page.setViewportSize(small);
  await expect.poll(async () => (await viewport()).zoom).toBeLessThan(original.zoom);
  await expect.poll(async () => (await viewport()).inset).toBeGreaterThanOrEqual(26);
  const compact = await viewport();
  await canvas.hover();
  await page.mouse.wheel(0, 120);
  await expect.poll(async () => (await viewport()).zoom).toBeLessThan(compact.zoom);
  const manual = await viewport();
  await page.setViewportSize(large);
  await page.waitForTimeout(250);
  expect((await viewport()).zoom).toBeCloseTo(manual.zoom, 3);
  await page.getByTestId("mindmap-fit").click();
  await expect.poll(async () => {
    const value = await viewport();
    return Math.abs(value.zoom - original.zoom) < 0.002 && value.inset >= 26;
  }).toBe(true);
  await page.setViewportSize(small);
  await expect.poll(async () => {
    const value = await viewport();
    return Math.abs(value.zoom - compact.zoom) < 0.002 && value.inset >= 26;
  }).toBe(true);
});

test("course mind map keeps long multilingual lesson labels inside their nodes", async ({page}) => {
  const titles = [
    "通过网络请求追踪和诊断跨域资源访问过程中发生的状态变化",
    "UnderstandingAsynchronousRequestLifecycleAndErrorRecovery",
    "检查 HTTP 响应并比较请求参数与状态码",
  ];
  const nodes = titles.map((title, index) =>
    ({id: `lesson${index}`, index: index + 1, title, status: "未开始", kind: "概念"}));
  const edges = nodes.slice(1).map((node, index) => ({from: nodes[index].id, to: node.id}));
  await page.route("**/api/courses/long-label-demo*", route => route.fulfill({json: {
    subject: {slug: "long-label-demo", name: "图谱长标签", status: "进行中"}, graph: {nodes, edges},
  }}));
  await page.setViewportSize({width: 880, height: 600});
  await page.goto("/courses?subject=long-label-demo&view=graph");
  const canvas = page.getByTestId("course-graph-canvas");
  await expect(page.getByTestId("mindmap-root")).toBeVisible();
  await expect(page.getByTestId("graph-node-lesson1")).toContainText(titles[1]);
  const labelsFit = () => canvas.evaluate(element => {
    const nodes = Array.from(element.querySelectorAll('[data-testid^="graph-node-"]')) as HTMLElement[];
    return nodes.length === 3 && nodes.every(node => {
      const rect = node.getBoundingClientRect();
      const label = node.querySelector("span.break-words") as HTMLElement | null;
      if (!label) return false;
      const labelRect = label.getBoundingClientRect();
      return node.offsetWidth <= 300 && labelRect.left >= rect.left - 1 && labelRect.right <= rect.right + 1 &&
        labelRect.top >= rect.top - 1 && labelRect.bottom <= rect.bottom + 1 &&
        node.scrollWidth <= node.clientWidth + 1 && node.scrollHeight <= node.clientHeight + 1;
    });
  });
  await expect.poll(labelsFit).toBe(true);
  await page.getByRole("button", {name: "切换到暗夜模式"}).click();
  await page.setViewportSize(desktopViewports[0]);
  await expect.poll(() => canvas.evaluate(element => {
    const world = element.querySelector('[data-testid="mindmap-world"]') as HTMLElement;
    return new DOMMatrix(getComputedStyle(world).transform).a;
  })).toBeGreaterThan(1);
  await expect.poll(labelsFit).toBe(true);
});

test("concept editor keeps actions in view and restores keyboard focus", async ({page}) => {
  await page.setViewportSize({width: 880, height: 600});
  await page.goto("/misconceptions");
  const trigger = page.getByRole("button", {name: "记一条"});
  await trigger.press("Enter");
  const dialog = page.getByRole("dialog", {name: "记入概念本"});
  await expect(dialog.getByTitle("关闭")).toBeFocused();
  await expect(dialog.locator(":required")).toHaveCount(5);
  const save = dialog.getByRole("button", {name: "保存"});
  await expect(save).toBeDisabled();
  await expect(save).toBeInViewport({ratio: 1});
  await page.setViewportSize({width: 320, height: 480});
  await dialog.getByLabel("关联节点").focus();
  await expect(save).toBeInViewport({ratio: 1});
  expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  await page.keyboard.press("Escape");
  await expect(trigger).toBeFocused();
});
