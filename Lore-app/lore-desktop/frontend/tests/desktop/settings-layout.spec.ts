import {expect, test} from "@playwright/test";

test("插件管理不再出现在设置侧栏", async ({page}) => {
  await page.setViewportSize({width: 880, height: 600});
  await page.goto("/settings/providers");
  const nav = page.getByRole("navigation", {name: "设置导航"});
  await expect(nav.getByRole("link", {name: "课程质量"})).toHaveCount(0);
  await expect(nav.getByRole("link", {name: "插件与环境"})).toHaveCount(0);
  await expect(page).not.toHaveURL(/\/settings\/plugins/);
});

test("无效课程链接支持重试和返回课程库", async ({page}) => {
  await page.goto("/courses?subject=missing-fixture&node=missing&section=reading");
  await expect(page.locator("main").getByRole("alert")).toContainText("当前工作区找不到这门课程");
  await expect(page.getByRole("navigation", {name: "课程导航"})).toHaveCount(0);
  const response = page.waitForResponse(res => res.url().includes("/api/courses/missing-fixture"));
  await page.getByRole("button", {name: "重新读取"}).click();
  expect((await response).status()).toBe(404);
  await page.getByRole("link", {name: "返回课程库"}).click();
  await expect(page.getByRole("region", {name: "课程库"})).toBeVisible();
});

test("设置侧栏固定在左侧，提供商列表与编辑区对齐，窄窗口无横向滚动", async ({page}) => {
  await page.goto("/settings/providers");
  const list = page.locator(".provider-list");
  const nav = page.getByRole("navigation", {name: "设置导航"});
  const panel = page.locator(".provider-layout");
  await expect(list.getByRole("button").first()).toBeVisible();
  for (const width of [1920, 1280, 1080, 880, 760, 480, 320]) {
    await page.setViewportSize({width, height: 600});
    const rail = (await nav.boundingBox())!;
    expect(rail.x + rail.width).toBeLessThan((await panel.boundingBox())!.x);
    await expect.poll(() => page.locator(".settings-page, .settings-body, .provider-layout, .provider-list, .provider-editor, .provider-detail-grid, .provider-fields")
      .evaluateAll(nodes => nodes.filter(el => el.scrollWidth > el.clientWidth + 1)
        .map(el => [el.className, el.clientWidth, el.scrollWidth]))).toEqual([]);
    await expect(list.getByRole("button").last()).toBeVisible();
    if (width >= 1080) {
      const left = (await page.locator(".provider-rail-heading").boundingBox())!;
      const right = (await page.locator(".provider-editor header").boundingBox())!;
      expect(Math.abs(left.y - right.y)).toBeLessThan(1);
      expect(Math.abs(left.height - right.height)).toBeLessThan(1);
      expect(left.x + left.width).toBeLessThan((await page.locator(".provider-editor").boundingBox())!.x);
      const side = (await page.locator(".provider-rail").boundingBox())!;
      expect(Math.abs(side.height - (await page.locator(".provider-editor").boundingBox())!.height)).toBeLessThan(1);
    }
    await page.locator(".settings-body").evaluate(el => { el.scrollTop = el.scrollHeight; });
    await expect(nav).toBeInViewport({ratio: 1});
    expect((await nav.boundingBox())!.y).toBeCloseTo(rail.y);
    await expect(page.getByRole("button", {name: "添加模型", exact: true})).toBeInViewport({ratio: 1});
    await page.locator(".settings-body").evaluate(el => { el.scrollTop = 0; });
  }
});

test("设置侧栏不再暴露插件或功能开关页面", async ({page}) => {
  await page.goto("/settings/providers");
  const nav = page.getByRole("navigation", {name: "设置导航"});
  await expect(nav.getByRole("link", {name: "插件与环境"})).toHaveCount(0);
  await expect(nav.getByRole("link", {name: "功能与显示"})).toHaveCount(0);
});
