import {expect, test} from "@playwright/test";

test("retrying an unbound lesson keeps the default separate from the new course", async ({page, request}) => {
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
  await page.goto("/generate?view=task");
  const picker = page.getByLabel("继续生成的模型");
  await expect(picker).toHaveValue("0");
  const nav = page.getByRole("navigation", {name: "AI 开课导航"});
  await nav.getByRole("link", {name: "课程设计助手"}).click();
  await expect(picker).toHaveCount(0);
  await page.getByLabel("课程生成模型").selectOption("1");
  await nav.getByRole("link", {name: "开课任务"}).click();
  await expect(picker).toHaveValue("0");
  await picker.selectOption("1");
  await nav.getByRole("link", {name: "课程设计助手"}).click();
  await nav.getByRole("link", {name: "开课任务"}).click();
  await expect(picker).toHaveValue("1");
  const main = page.locator("main");
  expect(await main.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  const button = page.getByRole("button", {name: "继续准备课件"});
  const modelBox = (await picker.boundingBox())!;
  const retryBox = (await button.boundingBox())!;
  expect(retryBox.height).toBe(modelBox.height);
  expect(retryBox.y).toBe(modelBox.y);
  await page.setViewportSize({width: 320, height: 480});
  await expect.poll(() => page.locator(".course-retry").evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  expect((await button.boundingBox())!.y).toBeGreaterThan((await picker.boundingBox())!.y);
  await picker.press("Tab");
  await expect(button).toBeFocused();
  const sent = page.waitForRequest(retry);
  await button.press("Enter");
  expect((await sent).postDataJSON().model).toMatchObject({provider_id: provider.id, model: "alternative"});
});

test("course creation distinguishes unavailable settings from an empty model list", async ({page}) => {
  await page.route("**/api/settings", route => route.fulfill({status: 503, body: "offline"}));
  await page.setViewportSize({width: 760, height: 660});
  await page.goto("/generate");
  const picker = page.getByLabel("课程生成模型");
  await expect(page.getByRole("button", {name: "重新检查"})).toBeVisible();
  await expect(picker).toContainText("模型读取失败");
  await page.route("**/api/settings", route => route.fulfill({json: {providers: [], active: {provider_id: "", model: ""}}}));
  await page.getByRole("button", {name: "重新检查"}).press("Enter");
  await expect(picker).toContainText("暂无可用模型");
  await expect(picker).toBeDisabled();
  await expect(page.getByRole("link", {name: "模型设置", exact: true})).toHaveAttribute("href", "/settings/providers");
  await expect(page.getByRole("button", {name: "发送目标"})).toBeDisabled();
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

test("图片附件可以用键盘预览、关闭并恢复焦点", async ({page, request}) => {
  const settings = await (await request.get("/api/settings")).json();
  const provider = settings.providers[0];
  Object.assign(provider, {api_key: "fixture-only", enabled: true, models: [{name: "fixture-chat", enabled: true}]});
  settings.active = {provider_id: provider.id, model: "fixture-chat"};
  expect((await request.put("/api/settings", {data: settings})).ok()).toBe(true);
  await page.goto("/chat");
  const input = page.getByRole("textbox", {name: "对话消息"});
  await expect(input).toBeEditable();
  const image = {name: "sample.png", mimeType: "image/png", buffer: Buffer.from(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=", "base64")};
  await page.locator('input[type="file"]').setInputFiles(image);
  const remove = page.getByRole("button", {name: "移除 sample.png"});
  await expect(remove).toBeVisible();
  expect((await remove.boundingBox())!.width).toBeGreaterThanOrEqual(40);
  await input.fill("请查看图片");
  await page.getByRole("button", {name: "发送", exact: true}).click();
  const preview = page.getByRole("button", {name: "预览 sample.png"});
  await preview.press("Enter");
  const dialog = page.getByRole("dialog", {name: "图片预览"});
  await expect(dialog.getByRole("button", {name: "关闭图片预览"})).toBeFocused();
  await expect.poll(() => dialog.locator("img").evaluate(el => (el as HTMLImageElement).naturalWidth)).toBe(1);
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(preview).toBeFocused();
});

test("editing and deleting chat turns persists across desktop reloads", async ({page, request}) => {
  const settings = await (await request.get("/api/settings")).json();
  const provider = settings.providers[0];
  Object.assign(provider, {api_key: "fixture-only", enabled: true, models: [{name: "fixture-chat", enabled: true}]});
  settings.active = {provider_id: provider.id, model: "fixture-chat"};
  expect((await request.put("/api/settings", {data: settings})).ok()).toBe(true);
  await page.goto("/chat");
  const input = page.getByRole("textbox");
  const messages = page.getByTestId("chat-messages");
  const original = "桌面会话编辑原始问题";
  await page.locator('input[type="file"]').setInputFiles({
    name: "edit-note.txt", mimeType: "text/plain", buffer: Buffer.from("用于编辑测试的附件"),
  });
  await expect(page.getByText("edit-note.txt")).toBeVisible();
  await input.fill(original);
  await page.getByTitle("发送", {exact: true}).click();
  await expect(messages.getByText("第四段：本次回复到此结束，欢迎继续提问。")).toBeVisible();
  await expect(page.getByTitle("停止", {exact: true})).toHaveCount(0);
  await expect(messages.locator('a[download="edit-note.txt"]')).toBeVisible();
  await input.fill("桌面会话后续问题");
  await page.getByTitle("发送", {exact: true}).click();
  await expect(messages.getByText("第四段：本次回复到此结束，欢迎继续提问。")).toHaveCount(2);
  await expect(page.getByTitle("停止", {exact: true})).toHaveCount(0);

  const session = (await (await request.get("/api/sessions")).json())
    .find((item: {title: string}) => item.title === original);
  expect(session).toBeTruthy();
  const readSession = async () => (await request.get(`/api/sessions/${session.id}`)).json();
  expect((await readSession()).messages).toHaveLength(4);

  await messages.getByText(original, {exact: true}).hover();
  await page.getByTestId("user-message-edit").first().click();
  const attachment = page.getByTestId("message-edit-attachment");
  await expect(attachment).toContainText("edit-note.txt");
  await attachment.getByTitle("移除 edit-note.txt").click();
  await expect(attachment).toHaveCount(0);
  await page.getByTestId("message-edit-cancel").click();
  await expect(messages.locator('a[download="edit-note.txt"]')).toBeVisible();

  await page.getByTestId("user-message-edit").first().click();
  await expect(attachment).toContainText("edit-note.txt");
  await attachment.getByTitle("移除 edit-note.txt").click();
  await page.getByTestId("message-edit-input").fill("桌面会话修订问题");
  await page.getByTestId("message-edit-submit").click();
  await expect(messages.getByText("桌面会话修订问题", {exact: true})).toBeVisible();
  await expect(messages.getByText("第四段：本次回复到此结束，欢迎继续提问。")).toHaveCount(1);
  await expect(page.getByTitle("停止", {exact: true})).toHaveCount(0);
  await expect(messages.getByText("桌面会话后续问题", {exact: true})).toHaveCount(0);
  await expect(messages.locator('a[download="edit-note.txt"]')).toHaveCount(0);
  const edited = await readSession();
  expect(edited.messages).toHaveLength(2);
  expect(edited.messages[0].content).toContain("桌面会话修订问题");
  expect(edited.messages[0].attachments ?? []).toHaveLength(0);

  await page.reload();
  await page.getByRole("complementary", {name: "会话列表"})
    .getByRole("button", {name: edited.title, exact: true}).click();
  await expect(messages.getByText("桌面会话修订问题", {exact: true})).toBeVisible();
  await expect(messages.getByText("第四段：本次回复到此结束，欢迎继续提问。")).toBeVisible();
  await page.getByTestId("turn-delete").click();
  await expect(page.getByTestId("turn-delete-confirm")).toBeVisible();
  await page.getByTestId("turn-delete-confirm-no").click();
  await expect(messages.getByText("桌面会话修订问题", {exact: true})).toBeVisible();
  await page.getByTestId("turn-delete").click();
  await page.getByTestId("turn-delete-confirm-yes").click();
  await expect(messages.getByText("桌面会话修订问题", {exact: true})).toHaveCount(0);
  await expect.poll(async () => (await readSession()).messages).toEqual([]);
  await page.reload();
  await page.getByRole("complementary", {name: "会话列表"})
    .getByRole("button", {name: (await readSession()).title, exact: true}).click();
  await expect(messages.getByText("桌面会话修订问题", {exact: true})).toHaveCount(0);
});

for (const scenario of ["partial503", "empty503", "unexpected_eof", "transport_error"]) {
  test(`chat stream error ${scenario} survives reopening the desktop conversation`, async ({page, request}) => {
    const settings = await (await request.get("/api/settings")).json();
    const provider = settings.providers[0];
    Object.assign(provider, {api_key: "fixture-only", enabled: true, models: [{name: "fixture-chat", enabled: true}]});
    settings.active = {provider_id: provider.id, model: "fixture-chat"};
    expect((await request.put("/api/settings", {data: settings})).ok()).toBe(true);
    await page.route("**/api/chat/stream", route => route.continue({
      postData: JSON.stringify({...route.request().postDataJSON(), fixture_scenario: scenario}),
    }));
    await page.goto("/chat");
    const message = `桌面流异常 ${scenario}`;
    await page.getByRole("textbox").fill(message);
    await page.getByTitle("发送", {exact: true}).click();
    const notice = page.getByTestId("error-notice");
    await expect(notice).toHaveAttribute("data-error-tone", "danger");
    await expect(notice).toHaveAttribute("role", "alert");
    await expect(notice).toHaveAttribute("data-error-code", /\S+/);
    if (scenario.endsWith("503")) {
      await expect(notice).toContainText("503");
    }
    const partial = page.getByTestId("chat-messages").getByText("我已经开始整理这节课，但回复尚未完成。");
    await expect(partial).toHaveCount(scenario === "empty503" ? 0 : 1);
    const toggle = notice.getByTestId("error-notice-toggle");
    await expect(toggle).toHaveAttribute("aria-expanded", "false");
    await toggle.click();
    await expect(toggle).toHaveAttribute("aria-expanded", "true");
    await expect(notice.getByTestId("error-notice-detail")).toBeVisible();
    await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
    await notice.getByTestId("error-notice-copy").click();
    await expect(notice.getByTestId("error-notice-copied")).toBeVisible();

    const session = (await (await request.get("/api/sessions")).json())
      .find((item: {title: string}) => item.title === message);
    expect(session).toBeTruthy();
    const readSession = async () => (await request.get(`/api/sessions/${session.id}`)).json();
    await expect.poll(async () => (await readSession()).streaming).toBe(false);
    const stored = await readSession();
    expect(stored.messages).toHaveLength(2);
    expect(stored.messages[1]).toMatchObject({role: "assistant", stream_state: "error"});
    expect(stored.messages[1].error).toBeTruthy();
    await page.reload();
    await page.getByRole("complementary", {name: "会话列表"})
      .getByRole("button", {name: message, exact: true}).click();
    await expect(notice).toHaveAttribute("data-error-tone", "danger");
    await expect(partial).toHaveCount(scenario === "empty503" ? 0 : 1);
  });
}

test("switching conversations and workspaces during a tool stream preserves the ordered reply", async ({page, request}) => {
  const settings = await (await request.get("/api/settings")).json();
  const provider = settings.providers[0];
  Object.assign(provider, {api_key: "fixture-only", enabled: true, models: [{name: "fixture-chat", enabled: true}]});
  settings.active = {provider_id: provider.id, model: "fixture-chat"};
  expect((await request.put("/api/settings", {data: settings})).ok()).toBe(true);
  const firstTitle = "请整理本轮学习内容";
  const secondTitle = "流式测试其他会话";
  const created = await request.post("/api/sessions", {data: {title: firstTitle}});
  expect(created.ok()).toBe(true);
  const first = await created.json();
  expect((await request.post("/api/sessions", {data: {title: secondTitle}})).ok()).toBe(true);
  await page.route("**/api/chat/stream", route => route.continue({
    postData: JSON.stringify({...route.request().postDataJSON(), fixture_scenario: "stream_order"}),
  }));
  await page.goto("/chat");
  const sidebar = page.getByRole("complementary", {name: "会话列表"});
  const title = page.getByTestId("chat-title");
  const messages = page.getByTestId("chat-messages");
  const reply = messages.locator("> div").last();
  const firstButton = sidebar.getByRole("button", {name: firstTitle, exact: true});
  await firstButton.click();
  await expect(title).toHaveText(firstTitle);
  await page.getByRole("textbox").fill(firstTitle);
  await page.getByTitle("发送", {exact: true}).click();
  await expect(reply.getByText("先检查学习进度。")).toBeVisible();
  await expect(reply.getByTestId("tool-card").first()).toContainText("调用中");
  await sidebar.getByRole("button", {name: secondTitle, exact: true}).click();
  await expect(title).toHaveText(secondTitle);
  await firstButton.click();
  await expect(title).toHaveText(firstTitle);
  const readSession = async () => (await request.get(`/api/sessions/${first.id}`)).json();
  expect((await readSession()).streaming).toBe(true);
  const nav = page.getByRole("navigation", {name: "主导航"});
  await nav.getByRole("link", {name: "我的课程"}).click();
  await expect(page).toHaveURL(/\/courses$/);
  await nav.getByRole("link", {name: "对话", exact: true}).click();
  await expect(title).toHaveText(firstTitle);
  await expect(reply.getByText("本轮学习内容已整理完成。")).toBeVisible();
  await expect.poll(async () => (await readSession()).streaming).toBe(false);
  const stored = await readSession();
  expect(stored.messages).toHaveLength(2);
  expect(stored.messages[1]).toMatchObject({role: "assistant", stream_state: "completed"});
  expect(stored.messages[1].tools).toHaveLength(2);
  const expectedParts = ["reasoning", "text", "tool", "text", "tool", "text"];
  const parts = reply.getByTestId("assistant-parts").locator("[data-part-type]");
  const readParts = () => parts.evaluateAll(els => els.map(el => el.getAttribute("data-part-type")));
  await expect.poll(readParts).toEqual(expectedParts);
  await expect(page.getByTestId("error-notice")).toHaveCount(0);
  await page.reload();
  await firstButton.click();
  await expect(reply.getByText("本轮学习内容已整理完成。")).toBeVisible();
  await expect.poll(readParts).toEqual(expectedParts);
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
