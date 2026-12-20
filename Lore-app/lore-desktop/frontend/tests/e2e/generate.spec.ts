import { expect, test } from "@playwright/test";

test.beforeEach(async ({page}) => {
  // Exercise the direct generation flow without the desktop job service.
  await page.route("**/api/runtime", route => route.fulfill({json: {shared: false}}));
});

test("点击方向，由 AI 开课并生成第一课", async ({page}) => {
  await page.goto("/chat");
  await expect(page.getByTitle("新科目")).toHaveCount(0);
  await page.getByRole("link", {name:"AI 开课",exact:true}).click();
  await page.getByRole("button", {name:/AI 帮我选/}).click();
  await page.getByRole("button",{name:"生成我的课程"}).click();
  await expect(page.getByRole("heading",{name:"网络原理入门"})).toBeVisible();
  await expect(page.getByRole("link",{name:"开始第一课"})).toBeVisible({timeout:30000});
  await page.getByRole("link",{name:"开始第一课"}).click();
  await expect(page).toHaveURL(/courses\?subject=course-.*node=lesson\.001.*section=reading/);
});

test("自动判断学习基础，规划失败后保留目标", async ({page}) => {
  await page.route("**/api/courses/learn", async route => {
    expect(route.request().postDataJSON()).toMatchObject({goal:"学做数据报表",level:"自动判断"});
    await route.fulfill({status:422,json:{detail:"大纲未通过校验",problems:["缺少目标"]}});
  });
  await page.goto("/generate");
  const generate = page.getByRole("button", {name: "生成我的课程"});
  await expect(generate).toBeVisible();
  const goal = page.getByRole("textbox", {name: "学习目标", exact: true});
  await goal.fill("学做数据报表");
  await expect(generate).toBeEnabled();
  await generate.click();
  await expect(page.getByText(/大纲未通过校验/)).toBeVisible();
  await page.getByRole("link",{name:"返回课程设计助手"}).click();
  await expect(goal).toHaveValue("学做数据报表");
});

test("首课失败保留大纲，重试不重复建课", async ({page}) => {
  let plans=0;
  page.on("request",r=>{if(r.url().includes("/courses/learn"))plans++;});
  await page.route("**/nodes/*/produce",route=>route.fulfill({status:502,json:{detail:"暂时不可用"}}),{times:1});
  await page.goto("/generate");
  await page.getByRole("button",{name:/数据分析/}).click();
  await page.getByRole("button",{name:"生成我的课程"}).click();
  await expect(page.getByRole("alert").filter({hasText:"暂时不可用"})).toBeVisible();
  await page.getByRole("button",{name:"继续生成第一课"}).click();
  await expect(page.getByRole("link",{name:"开始第一课"})).toBeVisible({timeout:30000});
  expect(plans).toBe(1);
});
