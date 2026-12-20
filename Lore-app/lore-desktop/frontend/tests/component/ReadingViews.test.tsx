import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { readLesson, getLessonMaterials, submitInline } = vi.hoisted(() => ({
  readLesson: vi.fn(),
  getLessonMaterials: vi.fn(),
  submitInline: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({push: vi.fn()}),
  useSearchParams: () => new URLSearchParams("subject=demo&node=intro"),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {...actual, api: {
    ...actual.api, readLesson, getLessonMaterials, submitInline,
    getLessonRecommendation: vi.fn().mockResolvedValue(null),
    getReadingPosition: vi.fn().mockResolvedValue(null),
    startLearning: vi.fn().mockResolvedValue({node: {status: "学习中"}}),
    updateReadingPosition: vi.fn().mockResolvedValue(null),
  }};
});
vi.mock("@/lib/workspace", () => ({
  useWorkspace: () => ({activeWorkspace: null}),
}));

import { LessonView } from "@/components/LessonView";

beforeEach(() => {
  vi.clearAllMocks();
  getLessonMaterials.mockResolvedValue({
    seq: 1, node_id: "intro", file: "lessons/0001-intro.md", title: "测试课",
    availability: {state: "ready", missing: []}, readable: true, has_quiz: true,
  });
});

describe("LessonView 阅读入口", () => {
  it("旧题面中的多行输入保留空行，Python 片段保留缩进", async () => {
    readLesson.mockResolvedValue({
      markdown: "## 自测\n::: quiz L1 锚点：计数\n:::\n", version: "line-breaks",
      exercises: [
        {anchor: "计数", id: "计数#0", q: "文件内容如下：\n\nA\nB\n\nC\nD\n\n输出行数。", expected_output: "5"},
        {anchor: "计数", id: "计数#1", q: "执行代码后输出什么？\n\n```python\nif x:\n    print(x)\n```", opts: ["1", "0"], ans: 0},
        {anchor: "计数", id: "计数#2", q: "阅读代码：\n\nwith open(path) as f:\n    print(f.read())\n", opts: ["A", "B"], ans: 0},
      ],
    });
    render(<LessonView/>);
    await screen.findByRole("textbox", {name: "运行结果"});
    expect(Array.from(document.querySelectorAll(".lesson-question pre code"), el => el.textContent)).toEqual([
      "A\nB\n\nC\nD\n", "if x:\n    print(x)\n", "with open(path) as f:\n    print(f.read())\n",
    ]);
  });

  it("切换分层保留输入，提示后重试复用提交编号，回看跳过空的自测节", async () => {
    readLesson.mockResolvedValue({
      markdown: "## 统计\n逐项计数。\n## 自测\n::: quiz L1 锚点：计数\n:::\n",
      version: "lesson", practice_version: "practice",
      exercises: [
        {anchor: "计数", tier: "快速自测", id: "a", q: "判断", opts: ["甲", "乙"], ans: 0},
        {anchor: "计数", tier: "独立实操", id: "b", q: "输出次数", hint: "看首尾", expected_output: "2"},
        {anchor: "计数", tier: "进阶挑战", id: "c", q: "空输入", opts: ["0", "1"], ans: 0},
      ],
    });
    submitInline.mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce({
      signal: {mode: "apply", independent: 0, weak: [], attempts: {b: {correct: true, tries: 1, first: false}}},
    });
    render(<LessonView/>);
    const practice = await screen.findByRole("button", {name: "独立实操"});
    fireEvent.click(practice);
    const box = screen.getByRole("textbox", {name: "运行结果"});
    fireEvent.change(box, {target: {value: "2"}});
    fireEvent.click(screen.getByText("查看提示"));
    await waitFor(() => expect(screen.getByText("看首尾")).toBeVisible());
    fireEvent.click(screen.getByRole("button", {name: "进阶挑战"}));
    fireEvent.click(practice);
    expect(box).toHaveValue("2");
    fireEvent.click(screen.getByRole("button", {name: "提交答案"}));
    fireEvent.click(await screen.findByRole("button", {name: "重试保存"}));
    await screen.findByRole("button", {name: /独立实操已答对/});
    const [first, retry] = submitInline.mock.calls;
    expect(first[2]).toMatchObject({assisted: true, value: "2", version: "practice", operation: expect.any(String)});
    expect(retry[2]).toEqual(first[2]);
    const section = screen.getByRole("heading", {name: "统计"}).closest("section")!;
    section.scrollIntoView = vi.fn();
    fireEvent.click(screen.getByRole("button", {name: /回看讲解/}));
    expect(section).toHaveFocus();
  });

  it("旧课标题引用与显式章节链接都跳到对应小节，代码与同名标题除外", async () => {
    readLesson.mockResolvedValue({
      markdown: "## 检查环境\n直接进入“保存工具箱脚本”这一节。[开始保存](#保存工具箱脚本)\n\n" +
        "`“保存工具箱脚本”` 和「重复」\n## 保存工具箱脚本\n正文\n## 重复\n甲\n## 重复\n乙",
      version: "links", exercises: [],
    });
    render(<LessonView/>);
    await screen.findByRole("link", {name: "开始保存"});
    const target = screen.getByRole("heading", {name: "保存工具箱脚本"}).closest("section")!;
    target.scrollIntoView = vi.fn();
    const inline = document.querySelectorAll(".lesson-section a");
    expect(inline).toHaveLength(2);
    expect(inline[0]).toHaveTextContent("保存工具箱脚本");
    for (const [index, name] of ["保存工具箱脚本", "开始保存"].entries()) {
      const link = document.querySelectorAll(".lesson-section a")[index];
      expect(link).toHaveTextContent(name);
      expect(link).toHaveAttribute("href", `#${target.id}`);
      fireEvent.click(link);
      expect(target).toHaveFocus();
    }
    expect(target.scrollIntoView).toHaveBeenCalledTimes(2);
  });

  it("编程题只比对输出，允许更正并按需查看示例，开放题展示自查依据", async () => {
    readLesson.mockResolvedValue({
      markdown: "## 自测\n::: quiz L1 锚点：练习\n:::\n", version: "output",
      exercises: [
        {anchor: "练习", id: "练习#0", q: "打印两行。", expected_output: " A\nB", sample_code: "print(' A\\nB')"},
        {anchor: "练习", id: "练习#1", q: "解释输出。", answer: "保留首行缩进。"},
      ],
    });
    render(<LessonView/>);
    const box = await screen.findByRole("textbox", {name: "运行结果"});
    const [submit, check] = screen.getAllByRole("button", {name: "提交答案"});
    expect(submit).toBeDisabled();
    fireEvent.change(box, {target: {value: "A\nB"}});
    fireEvent.click(submit);
    expect(screen.getByText(/输出不一致/)).toBeVisible();
    fireEvent.change(box, {target: {value: " A\nB\n"}});
    expect(screen.queryByText(/输出不一致/)).toBeNull();
    fireEvent.click(submit);
    expect(screen.getByText("运行结果正确")).toBeVisible();
    const example = screen.getByText("查看示例代码");
    expect(example.closest("details")).not.toHaveAttribute("open");
    fireEvent.click(example);
    expect(screen.getByText(/print\(/)).toBeVisible();
    expect(screen.queryByText("保留首行缩进。")).toBeNull();
    fireEvent.change(screen.getByRole("textbox", {name: "记录自己的想法"}), {target: {value: "缩进"}});
    fireEvent.click(check);
    expect(screen.getByText("保留首行缩进。")).toBeVisible();
  });

  it("直接渲染课件并在原文检查选项", async () => {
    readLesson.mockResolvedValue({
      markdown: "---\ntitle: 测试课\n---\n## 一道短题\n\n::: quiz L1 锚点：示例\n:::\n",
      version: "test",
      exercises: [
        {anchor: "示例", id: "示例#0", q: "选出正确选项。", opts: ["不选我", "选我"], ans: 1, why: "这是解析。"},
        {anchor: "示例", id: "示例#1", q: "从列表选择。", opts: ["甲", "乙", "丙", "丁", "戊"], ans: 4, why: "列表解析。"},
      ],
    });
    render(<LessonView/>);
    expect(await screen.findByRole("heading", {name: "一道短题"})).toBeVisible();
    fireEvent.click(screen.getByRole("radio", {name: "选我"}));
    fireEvent.click(screen.getAllByRole("button", {name: "确认选项"})[0]);
    expect(await screen.findByText("回答正确")).toBeVisible();
    fireEvent.change(screen.getByRole("combobox", {name: "选择答案"}), {target: {value: "1"}});
    fireEvent.click(screen.getAllByRole("button", {name: "确认选项"})[1]);
    expect(await screen.findByText(/正确答案是 戊/)).toBeVisible();
    expect(readLesson).toHaveBeenCalledWith("demo", "intro", null, expect.any(AbortSignal));
  });

  it("读取失败显示错误态", async () => {
    readLesson.mockRejectedValue(new Error("课件读取失败"));
    render(<LessonView/>);
    expect(await screen.findByText("课件读取失败")).toBeVisible();
  });
});
