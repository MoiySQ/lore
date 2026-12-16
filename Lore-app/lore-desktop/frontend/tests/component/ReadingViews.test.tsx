import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { readLesson, getLessonMaterials } = vi.hoisted(() => ({
  readLesson: vi.fn(),
  getLessonMaterials: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({push: vi.fn()}),
  useSearchParams: () => new URLSearchParams("subject=demo&node=intro"),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {...actual, api: {
    ...actual.api, readLesson, getLessonMaterials,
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
