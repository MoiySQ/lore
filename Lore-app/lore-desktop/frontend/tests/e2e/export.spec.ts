import fs from "node:fs";
import path from "node:path";

import { expect, test } from "@playwright/test";

import { E2E_DATA_DIR } from "./constants";

test("export the static workspace and verify generated files", async ({ page }) => {
  await page.goto("/courses?subject=computer-networks");
  await page.getByRole("button", { name: "导出课程" }).click();

  const float = page.getByRole("status").filter({hasText: "已导出"});
  await expect(float).toBeVisible({ timeout: 30_000 });
  await expect(float).toContainText(/已导出 [1-9]\d* 个页面/);
  await expect(float).toContainText(/exports.+computer-networks/);

  const exportRoot = path.join(E2E_DATA_DIR, "exports", "computer-networks");
  // Lore runtime 直接生成离线阅读页
  expect(fs.existsSync(path.join(exportRoot, "index.html"))).toBe(true);
  expect(fs.readFileSync(path.join(exportRoot, "index.html"), "utf8")).toContain("Lore");
});

test("export failure shows the error detail in the float", async ({ page }) => {
  await page.goto("/courses?subject=computer-networks");
  await page.route("**/api/courses/computer-networks/export", (route) =>
    route.fulfill({
      status: 500,
      contentType: "application/json",
      body: JSON.stringify({ detail: "导出失败：模拟 Lore 导出器异常" }),
    }),
  );
  await page.getByRole("button", { name: "导出课程" }).click();

  await expect(page.getByText("导出失败：模拟 Lore 导出器异常")).toBeVisible();
  await expect(page.getByText(/已导出 \d+ 个页面/)).toHaveCount(0);
});
