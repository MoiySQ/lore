import { expect, test } from "@playwright/test";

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

test("course header keeps the title and export instead of status or progress controls", async ({ page }) => {
  await page.goto("/courses?subject=computer-networks");

  await expect(page.getByRole("heading", { name: "计算机网络" })).toBeVisible();
  await expect(page.getByRole("button", { name: "导出课程" })).toBeVisible();
  await expect(page.getByTestId("subject-status")).toHaveCount(0);
  await expect(page.getByText(/\d+ \/ \d+ 课时已完成/)).toHaveCount(0);
  await expect(page.getByText("课件生成记录")).toHaveCount(0);
  await expect(page.getByText("全部开课任务")).toHaveCount(0);
});

test("course task history lives in the AI course task view", async ({ page }) => {
  const job = {
    id: "task-1",
    kind: "course",
    status: "ready",
    stage: "已完成",
    goal: "学习计算机网络",
    model: null,
    ready: true,
    started: false,
    error: "",
    course: {
      name: "计算机网络",
      lessons: ["分层模型与封装"],
      target: { slug: "computer-networks", id: "net.layers", title: "分层模型与封装", workspace: "" },
    },
  };
  await page.route("**/api/course-jobs", route => route.fulfill({ json: job }));
  await page.route("**/api/course-jobs/summary*", route =>
    route.fulfill({ json: { items: [job], limit: 12, offset: 0, has_more: false } }));
  await page.route("**/api/course-jobs/history/computer-networks", route =>
    route.fulfill({ json: [{
      id: "lesson-failed", status: "failed", stage: "课件尚未完成", error: "缺少练习材料",
      ready: false, started: false, course: { target: { title: "分层模型与封装" } },
    }] }));

  await page.goto("/generate?view=task");
  await expect(page.getByRole("heading", { name: "计算机网络" })).toBeVisible();
  await page.getByText("全部开课任务").click();
  await expect(page.getByText("全部开课任务").locator("..").getByText("计算机网络")).toBeVisible();
  await page.getByText("课件生成记录").click();
  await expect(page.getByText("缺少练习材料")).toBeVisible();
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
