import {expect, test} from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

test("retrying an unbound lesson keeps the default separate from the new course draft", async ({page, request}) => {
  const settings = await (await request.get("/api/settings")).json();
  const provider = settings.providers[0];
  Object.assign(provider, {enabled: true, has_key: true, models: [
    {name: "default", enabled: true}, {name: "alternative", enabled: true, display_name: "长名称".repeat(30)},
  ]});
  settings.active = {provider_id: provider.id, model: "default"};
  const job = {id: crypto.randomUUID(), kind: "lesson", status: "failed", stage: "课件准备中断",
    model: null, error: "请重试", ready: false, started: false, course: null};
  await page.route("**/api/settings", route => route.fulfill({json: settings}));
  await page.route("**/api/course-jobs", route => route.fulfill({json: job}));
  const retry = `**/api/course-jobs/${job.id}/retry`;
  await page.route(retry, route => route.fulfill({json: job}));
  await page.setViewportSize({width: 760, height: 660});
  await page.goto("/courses?view=create");
  const picker = page.getByLabel("继续生成的模型");
  await expect(picker).toHaveValue("0");
  await page.getByLabel("课程生成模型").selectOption("1");
  await expect(picker).toHaveValue("0");
  await picker.selectOption("1");
  const main = page.locator("main");
  expect(await main.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  await picker.press("Tab");
  const button = page.getByRole("button", {name: "继续准备课件"});
  await expect(button).toBeFocused();
  const sent = page.waitForRequest(retry);
  await button.press("Enter");
  expect((await sent).postDataJSON().model).toMatchObject({provider_id: provider.id, model: "alternative"});
});

test("course creation distinguishes unavailable settings from an empty model list", async ({page}) => {
  await page.route("**/api/settings", route => route.fulfill({status: 503, body: "offline"}));
  await page.setViewportSize({width: 760, height: 660});
  await page.goto("/courses?view=create");
  const picker = page.getByLabel("课程生成模型");
  await expect(page.getByRole("button", {name: "重新检查"})).toBeVisible();
  await expect(picker).toContainText("模型读取失败");
  await page.route("**/api/settings", route => route.fulfill({json: {providers: [], active: {provider_id: "", model: ""}}}));
  await page.getByRole("button", {name: "重新检查"}).press("Enter");
  await expect(picker).toContainText("暂无可用模型");
  await expect(picker).toBeDisabled();
  await expect(page.getByRole("link", {name: "模型设置", exact: true})).toHaveAttribute("href", "/settings/providers");
  await expect(page.getByRole("button", {name: "生成我的课程"})).toBeDisabled();
});

test("a failed connection test only marks its own button busy and handles non-JSON errors", async ({page}) => {
  await page.route("**/api/desktop-sync/settings", route => route.fulfill({json: {
    url: "https://sync.example.invalid/", username: "", password_set: false, last_sync: null,
  }}));
  let finish!: () => void;
  const pending = new Promise<void>(resolve => {finish = resolve;});
  await page.route("**/api/desktop-sync/test", async route => {
    await pending;
    await route.fulfill({status: 503, body: "Service Unavailable"});
  });
  await page.goto("/settings/sync");
  const check = page.getByRole("button", {name: "测试连接"});
  const sync = page.getByRole("button", {name: "立即同步"});
  try {
    await check.click();
    await expect(check).toHaveAttribute("aria-busy", "true");
    await expect(sync).toHaveAttribute("aria-busy", "false");
    await expect(sync).toBeDisabled();
  } finally {
    finish();
  }
  await expect(page.getByRole("region", {name: "云同步"}).getByRole("alert")).toHaveText("同步服务暂时不可用。");
  await expect(check).toBeEnabled();
});

test("theme settings and sidebar stay synchronized with the system theme", async ({page}) => {
  await page.emulateMedia({colorScheme: "light"});
  await page.goto("/settings/theme");
  const root = page.locator("html");
  const system = page.getByRole("button", {name: /跟随系统/});
  const dark = page.getByRole("button", {name: /暗夜模式.*暗光/});
  await expect(system).toHaveAttribute("aria-pressed", "true");
  const green = page.getByRole("button", {name: /经典墨绿/});
  await green.focus();
  await green.press("Enter");
  await expect(green).toHaveAttribute("aria-pressed", "true");
  await expect(root).toHaveAttribute("data-palette", "green");
  await dark.click();
  await expect(root).toHaveAttribute("data-theme", "dark");
  await page.getByTitle("切换到亮色模式").click();
  await expect(root).toHaveAttribute("data-theme", "light");
  await expect(page.getByRole("button", {name: /浅色模式.*清晰/})).toHaveAttribute("aria-pressed", "true");
  await page.emulateMedia({colorScheme: "dark"});
  await expect(root).toHaveAttribute("data-theme", "light");
  await system.click();
  await expect(root).toHaveAttribute("data-theme", "dark");
  await page.emulateMedia({colorScheme: "light"});
  await expect(root).toHaveAttribute("data-theme", "light");
});

test("sync settings can be loaded again after a transient failure", async ({page}) => {
  let recovered = false;
  const saved = {url: "https://sync.example.invalid/", username: "", password_set: false, last_sync: null};
  await page.route("**/api/desktop-sync/settings", async route => {
    if (route.request().method() === "PUT") return route.fulfill({json: saved});
    if (!recovered) return route.fulfill({status: 503, json: {detail: "暂时无法读取同步设置"}});
    return route.fulfill({json: saved});
  });
  await page.route("**/api/desktop-sync/run", route => route.fulfill({json: {
    result: "conflict", local: "local", remote: "remote",
    changes: {attachments: {added: 1, modified: 0, removed: 1}, unlisted: true},
  }}));
  await page.goto("/settings/sync");
  await expect(page.getByText("暂时无法读取同步设置", {exact: true})).toBeVisible();
  const save = page.getByRole("button", {name: "保存设置"});
  await expect(save).toBeDisabled();
  recovered = true;
  await page.getByRole("button", {name: "重新加载设置"}).click();
  await expect(save).toBeEnabled();
  await save.click();
  await expect(page.getByText("WebDAV 设置已保存。", {exact: true})).toBeVisible();
  await page.getByRole("button", {name: "立即同步"}).click();
  const conflict = page.getByRole("region", {name: "同步冲突"});
  await expect(conflict.getByRole("row", {name: "附件 1 0 1"})).toBeVisible();
  await expect(conflict.getByText("还有未列出的变化。")).toBeVisible();
  await expect(conflict.getByText(/替换云端快照/)).toBeVisible();
});

test("an attached file and stopped chat are restored through the desktop entry", async ({page, request}) => {
  const settings = await (await request.get("/api/settings")).json();
  const provider = settings.providers[0];
  Object.assign(provider, {api_key: "fixture-only", enabled: true, models: [{name: "fixture-chat", enabled: true}]});
  settings.active = {provider_id: provider.id, model: "fixture-chat"};
  expect((await request.put("/api/settings", {data: settings})).ok()).toBe(true);
  await page.goto("/chat");
  const input = page.getByRole("textbox");
  await expect(input).toBeEditable();
  let finishUpload!: () => void;
  const held = new Promise<void>(resolve => {finishUpload = resolve;});
  await page.route("**/api/uploads", async route => {
    const response = await route.fetch();
    await held;
    await route.fulfill({response});
  });
  await page.locator('input[type="file"]').setInputFiles({
    name: "desktop-note.txt", mimeType: "text/plain", buffer: Buffer.from("这是一份隔离测试笔记。"),
  });
  await expect(page.getByText("desktop-note.txt")).toBeVisible();
  await input.fill("请读这份测试笔记");
  await page.getByTitle("发送", {exact: true}).click();
  finishUpload();
  const messages = page.getByTestId("chat-messages");
  await expect(messages.locator('a[download="desktop-note.txt"]')).toBeVisible();
  await expect(messages.getByText(/这是固定测试回复的第一段/)).toBeVisible();
  const status = page.waitForResponse(response => response.url().endsWith("/stream-status") && response.ok());
  await page.getByTitle("停止", {exact: true}).click();
  await status;
  await expect(input).toBeEnabled();
  const session = (await (await request.get("/api/sessions")).json())
    .find((item: {title: string}) => item.title === "请读这份测试笔记");
  expect(session).toBeTruthy();
  const stored = await (await request.get("/api/sessions/" + session.id)).json();
  expect(stored.streaming).toBe(false);
  expect(stored.messages[0].attachments[0].filename).toBe("desktop-note.txt");
});

test("legacy QA records remain internal on the course and library screens", async ({page, request}) => {
  const data = process.env.STUDYMATE_DESKTOP_E2E_DATA;
  if (!data || !path.basename(data).startsWith("studymate-desktop-e2e-")) throw Error("Missing isolated test data");
  const workspace = path.join(data, "local", "workspace");
  const slug = "legacy-desktop-ticket";
  const id = "desktoplegacy01";
  const course = path.join(workspace, ".learning", "subjects", slug);
  fs.mkdirSync(path.dirname(course), {recursive: true});
  fs.mkdirSync(course);
  fs.writeFileSync(path.join(course, "subject.yaml"), "name: Desktop legacy fixture\nslug: legacy-desktop-ticket\n");
  fs.writeFileSync(path.join(course, "curriculum.yaml"), "nodes: []\nedges: []\n");
  const ticketFile = path.join(data, "local", "tickets.json");
  const previousTickets = fs.existsSync(ticketFile) ? fs.readFileSync(ticketFile, "utf8") : undefined;
  const tickets = previousTickets === undefined ? [] : JSON.parse(previousTickets);
  fs.writeFileSync(ticketFile, JSON.stringify([...tickets, {
    id, slug, kind: "produce", base_label: "workspace", status: "待处理", node_id: null,
    created_at: Date.now() / 1000, updated_at: Date.now() / 1000, retries: 0,
    problems: [{owner: "讲解", path: "lessons/01.md", line: "", message: "桌面旧质检工单"}], artifacts: [],
  }]));
  try {
    await page.goto("/courses?subject=" + slug);
    await expect(page.getByRole("heading", {name: "Desktop legacy fixture"})).toBeVisible();
    await expect(page.getByTestId("subject-tickets-entry")).toHaveCount(0);
    await expect(page.getByText(/质检工单|待确认的旧工单/)).toHaveCount(0);
    await page.getByRole("link", {name: "课程库", exact: true}).click();
    await expect(page.getByRole("heading", {name: "我的课程"})).toBeVisible();
    await expect(page.getByTestId("pending-ownership-entry")).toHaveCount(0);
    const stored = await (await request.get("/api/tickets/" + id)).json();
    expect(stored.workspace).toBeFalsy();
  } finally {
    if (previousTickets === undefined) fs.rmSync(ticketFile, {force: true});
    else fs.writeFileSync(ticketFile, previousTickets);
    expect((await request.delete(`/api/courses/${slug}`)).ok()).toBe(true);
  }
});

test("home is visible while the runtime check is still in flight", async ({page}) => {
  let release!: () => void;
  const waiting = new Promise<void>(resolve => {release = resolve;});
  await page.route("**/api/runtime", async route => {
    await waiting;
    await route.continue();
  });
  try {
    const runtime = page.waitForRequest("**/api/runtime");
    await page.goto("/");
    await runtime;
    await expect(page.getByRole("heading", {name: "首页", exact: true})).toBeVisible();
    await expect(page.getByRole("link", {name: "我的课程", exact: true})).toBeVisible();
    await expect(page.getByText("正在打开本机学习空间…")).toHaveCount(0);
  } finally {
    release();
  }
});
