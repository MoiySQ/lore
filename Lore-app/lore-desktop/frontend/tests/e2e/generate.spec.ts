import { expect, test } from "@playwright/test";

test("点击方向，由 AI 开课并生成第一课", async ({page}) => {
  await page.goto("/chat");
  await expect(page.getByTitle("新科目")).toHaveCount(0);
  await page.getByRole("link", {name:"AI 开课",exact:true}).click();
  await page.getByRole("button", {name:/AI 帮我选/}).click();
  await expect(page.getByRole("heading",{name:"网络原理入门"})).toBeVisible();
  await expect(page.getByRole("link",{name:"开始第一课"})).toBeVisible({timeout:30000});
  await page.getByRole("link",{name:"开始第一课"}).click();
  await expect(page).toHaveURL(/lesson\?subject=course-.*node=demo.intro/);
});

test("学习意愿和基础传入，规划失败可重试", async ({page}) => {
  await page.route("**/api/courses/learn", async route => {
    expect(route.request().postDataJSON()).toEqual({goal:"学做数据报表",level:"零基础"});
    await route.fulfill({status:422,json:{detail:"大纲未通过校验",problems:["缺少目标"]}});
  });
  await page.goto("/generate");
  await page.getByLabel("学习目标").fill("学做数据报表");
  await page.locator("summary").filter({hasText: "高级设置"}).click();
  await page.getByText("零基础",{exact:true}).click();
  await page.getByRole("button",{name:"生成我的课程"}).click();
  await expect(page.getByText(/大纲未通过校验/)).toBeVisible();
  await expect(page.getByLabel("学习目标")).toHaveValue("学做数据报表");
});

test("首课失败保留大纲，重试不重复建课", async ({page}) => {
  let plans=0;
  page.on("request",r=>{if(r.url().includes("/courses/learn"))plans++;});
  await page.route("**/nodes/*/produce",route=>route.fulfill({status:502,json:{detail:"暂时不可用"}}),{times:1});
  await page.goto("/generate");
  await page.getByRole("button",{name:/数据分析/}).click();
  await page.getByRole("button",{name:"重试第一课"}).click();
  await expect(page.getByRole("link",{name:"开始第一课"})).toBeVisible({timeout:30000});
  expect(plans).toBe(1);
});
