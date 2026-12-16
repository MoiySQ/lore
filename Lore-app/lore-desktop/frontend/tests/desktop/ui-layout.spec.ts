import {expect, test, type APIRequestContext, type Page} from "@playwright/test";
import type {Core} from "cytoscape";

// Tauri's native menu occupies 20 logical pixels of the requested inner height.
const desktopViewports = [
  {width: 1280, height: 760},
  {width: 1360, height: 800},
  {width: 1440, height: 840},
  {width: 1480, height: 880},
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
  test(`desktop ${viewport.width}×${viewport.height} keeps main actions visible and course tabs aligned`, async ({page, request}) => {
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
    await page.getByRole("link", {name: "打开课程库"}).click();
    await expect(page.locator(".course-library-grid li")).toHaveCount(3);
    await fits(".course-library-grid");
    const tabs = page.getByRole("navigation", {name: "课程区"});
    const before = await tabs.boundingBox();
    await tabs.getByRole("link", {name: "AI 开课"}).click();
    await expect(page.getByLabel("课程生成模型")).toBeEnabled();
    expect(await tabs.boundingBox()).toEqual(before);
    await page.getByRole("button", {name: "旅行英语"}).click();
    await expect(page.getByRole("button", {name: "生成我的课程"})).toBeInViewport({ratio: 1});
    await expect(page.locator("#course-search-description")).toBeInViewport({ratio: 1});
    await fits(".course-create-grid");
    const goal = await page.locator(".course-goal-group").boundingBox();
    const options = await page.locator(".course-create-options").boundingBox();
    expect(goal?.height).toEqual(options?.height);
    await page.locator("summary").filter({hasText: "高级设置"}).click();
    await expect(page.getByRole("button", {name: "生成我的课程"})).toBeInViewport({ratio: 1});
    await page.goto("/settings/providers");
    await expect(page.getByRole("button", {name: "添加提供商"})).toBeInViewport({ratio: 1});
    await fits(".provider-layout");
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
  await page.goto("/");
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
  await sidebar.getByRole("link", {name: "我的课程"}).click();
  await expect(page).toHaveURL(/\/courses$/);
  await expect(expand).toBeVisible();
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
  for (const width of [880, 360, 320]) {
    await page.setViewportSize({width, height: 600});
    await expect(preview).toBeVisible();
    await expect(preview.locator("button, a, [tabindex]")).toHaveCount(0);
    await expect.poll(() => preview.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
    await expect(preview.locator(".theme-preview-nav")).toBeVisible({visible: width === 880});
    await expect(page.getByRole("combobox", {name: "设置", exact: true})).toBeVisible({visible: width < 880});
  }
  const picker = page.getByRole("combobox", {name: "设置", exact: true});
  await expect(picker).toHaveValue("/settings/theme");
  await picker.selectOption({label: "关于"});
  await expect(page).toHaveURL(/\/settings\/about$/);
  await page.goBack();
  await expect(picker).toHaveValue("/settings/theme");
  await page.setViewportSize(desktopViewports[3]);
  await expect(page.getByRole("navigation", {name: "设置导航"}).getByRole("link", {name: "外观与主题"}))
    .toHaveAttribute("aria-current", "page");
});

test("the smallest desktop window keeps the course action and search disclosure in view", async ({page, request}) => {
  await mockCourseModel(page, request);
  await page.setViewportSize({width: 880, height: 600});
  await page.goto("/courses?view=create");
  await expect(page.getByLabel("课程生成模型")).toBeEnabled();
  const submit = page.getByRole("button", {name: "生成我的课程"});
  await expect(submit).toBeDisabled();
  await expect(submit).toBeInViewport({ratio: 1});
  await expect(page.locator("#course-search-description")).toBeInViewport({ratio: 1});
  await page.getByRole("button", {name: "旅行英语"}).click();
  await expect(submit).toBeEnabled();
  await page.getByLabel("生成范围").selectOption("all");
  await expect(page.getByRole("button", {name: "生成全部课时"})).toBeInViewport({ratio: 1});
  await page.setViewportSize({width: 320, height: 480});
  const advanced = page.locator("summary").filter({hasText: "高级设置"});
  await advanced.press("Enter");
  await page.getByRole("radio", {name: "有基础", exact: true}).click();
  await advanced.press("Enter");
  await expect(advanced).toContainText("有基础");
  expect(await page.locator("form.learning-card").evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
});

test("course graph fits after resize and respects manual zoom until reset", async ({page}) => {
  await page.emulateMedia({reducedMotion: "reduce"});
  const nodes = ["基础概念", "动手练习", "综合应用"].map((title, index) =>
    ({id: `unit${index}`, index: index + 1, title, status: "未开始", kind: "概念"}));
  const edges = nodes.slice(1).map((node, index) => ({from: nodes[index].id, to: node.id}));
  await page.route("**/api/courses/resize-demo*", route => route.fulfill({json: {
    subject: {slug: "resize-demo", name: "图谱适配", status: "进行中"}, graph: {nodes, edges},
  }}));
  const large = desktopViewports[3];
  const small = {width: 880, height: 600};
  await page.setViewportSize(large);
  await page.goto("/courses?subject=resize-demo&view=graph");
  const canvas = page.getByTestId("course-graph-canvas");
  await expect(canvas.locator("canvas").first()).toBeVisible();
  // Read actual rendered node bounds, including the canvas transform, after real input.
  const viewport = () => canvas.evaluate(element => {
    const cy = (element as HTMLElement & {_cyreg: {cy: Core}})._cyreg.cy;
    const bounds = cy.nodes().renderedBoundingBox();
    const inset = Math.min(bounds.x1, bounds.y1, element.clientWidth - bounds.x2, element.clientHeight - bounds.y2);
    return {zoom: cy.zoom(), inset, height: cy.height()};
  });
  await expect.poll(async () => (await viewport()).inset).toBeCloseTo(24, 0);
  const original = await viewport();
  for (const size of desktopViewports) {
    await page.setViewportSize(size);
    await expect.poll(async () => (await viewport()).inset).toBeCloseTo(24, 0);
  }
  await page.setViewportSize(small);
  await expect.poll(async () => (await viewport()).zoom).toBeLessThan(original.zoom);
  const compact = await viewport();
  expect(compact.inset).toBeGreaterThan(20);
  await canvas.hover();
  await page.mouse.wheel(0, 120);
  await expect.poll(async () => (await viewport()).zoom).toBeLessThan(compact.zoom);
  const manual = await viewport();
  await page.setViewportSize(large);
  await expect.poll(async () => (await viewport()).height).toBe(original.height);
  expect((await viewport()).zoom).toBeCloseTo(manual.zoom);
  await page.getByTitle("重置视口").click();
  await expect.poll(async () => (await viewport()).zoom).toBeCloseTo(original.zoom);
  await page.setViewportSize(small);
  await expect.poll(async () => (await viewport()).zoom).toBeCloseTo(compact.zoom);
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
