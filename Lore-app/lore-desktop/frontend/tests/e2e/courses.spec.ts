import { expect, test } from "@playwright/test";

import { BACKEND_URL } from "./constants";

test("open a node detail and its lesson page", async ({ page }) => {
  await page.goto("/courses?subject=computer-networks");

  await expect(page.getByRole("heading", { name: "计算机网络" })).toBeVisible();
  await expect(page.getByTestId("course-outline")).toBeVisible();
  await page.getByTestId("outline-node-net.layers").click();

  await expect(page.getByRole("heading", { name: "分层模型与封装" })).toBeVisible();
  const detail = page.getByTestId("course-node-detail");
  await expect(
    detail.getByRole("paragraph").filter({hasText: "能画出一次网页请求经过的各层，并说清每层加了什么头"}).last(),
  ).toBeVisible();
  await expect(detail.getByRole("link", { name: "课件", exact: true })).toBeVisible();
  await detail.getByRole("link", { name: "课件", exact: true }).click();
  await expect(page).toHaveURL(/\/courses\?subject=computer-networks&node=net\.layers&section=reading/);
  await expect(page.getByRole("article", { name: "课件正文" })).toContainText("四层各管一段");
});

test("course outline is the default and navigation plus collapse remain usable", async ({page}) => {
  await page.goto("/courses?subject=computer-networks");

  await expect(page.getByTestId("course-outline")).toBeVisible();
  await expect(page.getByRole("link", {name: "课程大纲"})).toHaveAttribute("aria-current", "page");
  await page.getByRole("link", {name: "路线图谱"}).click();
  await expect(page).toHaveURL(/\/courses\?subject=computer-networks&view=graph/);
  await expect(page.getByLabel("路线图谱")).toBeVisible();
  await page.getByRole("link", {name: "课程大纲"}).click();
  await expect(page).toHaveURL(/\/courses\?subject=computer-networks(?:&|$)/);
  await expect(page.getByTestId("course-outline")).toBeVisible();
  const collapse = page.getByRole("button", {name: "收起大纲"});
  await collapse.click();
  await expect(page.getByTestId("course-outline")).toBeHidden();
  await page.getByRole("button", {name: "展开大纲"}).click();
  await expect(page.getByTestId("course-outline")).toBeVisible();
});

// 科目总览（2026-10-04 拍板 A）：状态从左侧边栏绿点移到课程页头部，并可就地改
test("course header shows the subject overview and edits the status in place", async ({
  page,
  request,
}) => {
  await page.goto("/courses?subject=computer-networks");

  const status = page.getByTestId("subject-status");
  await expect(status).toBeVisible();
  await expect(status).toHaveValue("进行中");
  await expect(page.getByText(/\d+ \/ \d+ 课时已完成/)).toBeVisible();

  await status.selectOption("暂停");
  await expect(status).toHaveValue("暂停");
  const afterSuspend = (await (await request.get(`${BACKEND_URL}/api/courses`)).json()) as Array<{
    slug: string;
    status: string;
  }>;
  expect(afterSuspend.find((c) => c.slug === "computer-networks")?.status).toBe("暂停");

  // 还原，避免污染同一轮里的其它用例
  await status.selectOption("进行中");
  await expect(status).toHaveValue("进行中");
});

test("a code block includes its explanation below the output", async ({page}) => {
  await page.goto("/courses?subject=computer-networks");
  await page.getByTestId("outline-node-net.ip").click();
  const detail = page.getByTestId("course-node-detail");
  await expect(detail.getByRole("link", {name: "课件", exact: true})).toBeVisible();
  await detail.getByRole("link", {name: "课件", exact: true}).click();
  const article = page.getByRole("article", {name: "课件正文"});
  await expect(article).toContainText("网关在不在这一块 False");
  await expect(article).toContainText("ping 192.168.1.1");
});

// 左侧边栏的科目行改成「选中」语义（去掉状态绿点后）：只表达当前在看的科目
test("the sidebar marks the subject currently open on the courses page", async ({ page }) => {
  await page.goto("/courses?subject=computer-networks");

  await expect(page.getByRole("heading", { name: "计算机网络" })).toBeVisible();
  await page.getByRole("link", { name: "我的课程" }).click();
  const library = page.getByRole("main");
  await expect(library.getByText("计算机网络")).toBeVisible();
  await library.getByRole("link", { name: /线性代数/ }).click();
  await expect(page).toHaveURL(/subject=linear-algebra/);
  await expect(page.getByRole("heading", { name: "线性代数" })).toBeVisible();
});
