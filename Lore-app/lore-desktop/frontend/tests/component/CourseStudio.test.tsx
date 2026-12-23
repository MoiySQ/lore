import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CourseStudio, useStudio } from "@/components/CourseStudio";
import type { CourseJob, CourseTurn, LearningContract } from "@/lib/learning";
import type { ActiveProvider } from "@/lib/types";

const { api, polling } = vi.hoisted(() => ({
  api: {
    interviewCourse: vi.fn(),
    createCourseJob: vi.fn(),
    getCourseJob: vi.fn(),
    createLessonJob: vi.fn(),
  },
  polling: { receive: undefined as ((result: CourseJob | null) => void) | undefined },
}));

vi.mock("@/lib/api", () => ({api}));
vi.mock("@/lib/useCourseJobPolling", () => ({
  activeCourseJob: (status: string) => status === "queued" || status === "running" || status === "cancelling",
  useCourseJobPolling: (...args: unknown[]) => {
    polling.receive = args[4] as (result: CourseJob | null) => void;
    return false;
  },
}));
vi.mock("@/lib/workspace", () => ({
  useWorkspace: () => ({
    refreshSubjects: vi.fn(),
  }),
}));

const model: ActiveProvider = {provider_id: "fixture", model: "fixture-model"};
const contract: LearningContract = {
  subject: "Python 文件整理",
  level: "初学者",
  known: ["会使用电脑文件夹"],
  environment: "Windows",
  deliverable: "生成可运行的整理脚本",
  must_have: ["按扩展名分类"],
  acceptance: ["运行后文件被移动到正确目录"],
  constraints: ["不能覆盖同名文件"],
  assumptions: [],
  out_of_scope: ["图形界面"],
  minutes_per_lesson: 20,
  lessons: 4,
  route: "项目驱动",
};

function Harness() {
  const studio = useStudio();
  const seed = (over: Partial<ReturnType<typeof useStudio>["draft"]> = {}) => {
    studio.setDraft(current => ({
      ...current,
      goal: "原始目标包含硬性限制",
      webSearch: true,
      allLessons: false,
      turns: [],
      answer: "",
      ...over,
    }));
  };
  return <div>
    <button type="button" onClick={() => seed()}>seed</button>
    <button type="button" onClick={() => seed({
      brief: {
        summary: "滚动摘要保留早期限制",
        level: "自动判断",
        question: "还有什么要求？",
        choices: [],
        contract,
      },
      turns: Array.from({length: 12}, (_, index) => ({
        question: `问题 ${index}`,
        answer: `回答 ${index}`,
      })),
    })}>seed-long</button>
    <button type="button" onClick={() => void studio.ask(model, "最后补充限制")}>ask</button>
    <button type="button" onClick={() => void studio.start(model)}>start</button>
    <output data-testid="draft">{JSON.stringify(studio.draft)}</output>
    <output data-testid="job">{JSON.stringify(studio.job)}</output>
  </div>;
}

beforeEach(() => {
  vi.clearAllMocks();
  polling.receive = undefined;
  api.interviewCourse.mockResolvedValue({
    summary: "滚动摘要保留早期限制",
    level: "自动判断",
    question: "还有什么要求？",
    choices: [],
    contract,
  });
  api.createCourseJob.mockResolvedValue({
    id: "job-1",
    status: "queued",
    stage: "排队中",
    error: "",
    ready: false,
    started: false,
    course: null,
  });
});

describe("CourseStudio 课程生成链路", () => {
  it("已打开课件的新任务结果会清理当前显示的旧任务", async () => {
    render(<CourseStudio><Harness /></CourseStudio>);

    await userEvent.click(screen.getByRole("button", {name: "seed"}));
    await userEvent.click(screen.getByRole("button", {name: "start"}));
    await waitFor(() => expect(screen.getByTestId("job")).toHaveTextContent('"id":"job-1"'));
    expect(polling.receive).toBeDefined();

    await act(async () => {
      polling.receive?.({
        id: "job-2",
        status: "ready",
        stage: "第一课已准备好",
        error: "",
        ready: true,
        started: true,
        course: null,
      });
    });

    expect(screen.getByTestId("job")).toHaveTextContent("null");
  });

  it("创建任务时使用滚动摘要、固定自动规划并保留契约", async () => {
    render(<CourseStudio><Harness /></CourseStudio>);
    await userEvent.click(screen.getByRole("button", {name: "seed-long"}));
    await userEvent.click(screen.getByRole("button", {name: "start"}));

    await waitFor(() => expect(api.createCourseJob).toHaveBeenCalledTimes(1));
    const [, goal, level, webSearch, allLessons, selectedModel, depth, sentContract] =
      api.createCourseJob.mock.calls[0];
    expect({goal, level, webSearch, allLessons, selectedModel, depth, sentContract}).toEqual({
      goal: "滚动摘要保留早期限制",
      level: "自动判断",
      webSearch: true,
      allLessons: false,
      selectedModel: model,
      depth: "自动",
      sentContract: contract,
    });
  });

  it("长访谈携带滚动摘要和最近十二轮，避免早期约束被最后一轮覆盖", async () => {
    render(<CourseStudio><Harness /></CourseStudio>);
    await userEvent.click(screen.getByRole("button", {name: "seed-long"}));
    await userEvent.click(screen.getByRole("button", {name: "ask"}));

    await waitFor(() => expect(api.interviewCourse).toHaveBeenCalledTimes(1));
    const [goal, level, turns] = api.interviewCourse.mock.calls[0] as [string, string, CourseTurn[]];
    expect(goal).toBe("滚动摘要保留早期限制");
    expect(level).toBe("自动判断");
    expect(turns).toHaveLength(12);
    expect(turns[0]).toEqual({question: "问题 1", answer: "回答 1"});
    expect(turns.at(-1)).toEqual({question: "还有什么要求？", answer: "最后补充限制"});
  });
});
