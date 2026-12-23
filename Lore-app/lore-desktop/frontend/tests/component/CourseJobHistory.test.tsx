import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { CourseJobHistory } from "@/components/CourseJobHistory";

const { getHistory, retry } = vi.hoisted(() => ({
  getHistory: vi.fn(),
  retry: vi.fn(),
}));

vi.mock("@/lib/api", () => ({api: {getLessonJobHistory: getHistory}}));
vi.mock("@/components/CourseStudio", () => ({
  useStudio: () => ({job: null, busy: false, retry}),
}));

it("shows the failed lesson and recovers that task by ID", async () => {
  getHistory.mockResolvedValue([{
    id: "failed-lesson",
    status: "failed",
    stage: "课件尚未完成",
    error: "缺少练习材料",
    ticket: "T-01",
    ready: false,
    started: false,
    course: {target: {title: "指针基础"}},
  }]);
  retry.mockResolvedValue(undefined);
  render(<CourseJobHistory slug="cpp"/>);
  expect(getHistory).not.toHaveBeenCalled();
  const details = screen.getByText("课件生成记录").closest("details")!;
  details.open = true;
  fireEvent(details, new Event("toggle"));
  expect(await screen.findByText("指针基础")).toBeVisible();
  expect(screen.getByText("缺少练习材料")).toBeVisible();
  expect(screen.queryByText(/T-01/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", {name: "恢复任务"}));
  await waitFor(() => expect(retry).toHaveBeenCalledWith("failed-lesson"));
});

it("clears records from the previous course while loading a switched course", async () => {
  const previous = [{
    id: "cpp-failed",
    status: "failed",
    stage: "课件尚未完成",
    error: "旧课程错误",
    ready: false,
    started: false,
    course: {target: {title: "旧课程课时"}},
  }];
  const next = [{
    id: "python-failed",
    status: "failed",
    stage: "课件尚未完成",
    error: "新课程错误",
    ready: false,
    started: false,
    course: {target: {title: "新课程课时"}},
  }];
  let releaseNext!: (rows: typeof next) => void;
  getHistory.mockImplementation((slug: string) => slug === "cpp"
    ? Promise.resolve(previous)
    : new Promise(resolve => { releaseNext = resolve; }));

  const view = render(<CourseJobHistory slug="cpp"/>);
  const details = screen.getByText("课件生成记录").closest("details")!;
  details.open = true;
  fireEvent(details, new Event("toggle"));
  await screen.findByText("旧课程课时");

  view.rerender(<CourseJobHistory slug="python"/>);
  await waitFor(() => expect(getHistory).toHaveBeenLastCalledWith("python", expect.any(AbortSignal)));
  expect(screen.queryByText("旧课程课时")).not.toBeInTheDocument();
  expect(screen.getByRole("status")).toHaveTextContent("正在读取生成记录");

  releaseNext(next);
  expect(await screen.findByText("新课程课时")).toBeVisible();
  expect(screen.queryByText("旧课程错误")).not.toBeInTheDocument();
});

it("only shows the cross-course task list when no course is associated yet", () => {
  render(<CourseJobHistory/>);
  expect(screen.getByText("全部开课任务")).toBeVisible();
  expect(screen.queryByText("课件生成记录")).not.toBeInTheDocument();
});

it("hides runtime diagnostics and downloads the runtime log for a failed job", async () => {
  getHistory.mockResolvedValue([{
    id: "failed-technical",
    status: "failed",
    stage: "课件尚未完成",
    error: "反推引擎校验未通过（outline_review）：独立大纲审校仍有 3 个阻断问题 [assessment]/[load]",
    phase: "review",
    ready: false,
    started: false,
    metrics: {estimated_cost_usd: 0.1, routes: {reverse_review: 2}},
    course: {target: {title: "网络原理"}},
  }]);
  const fetchMock = vi.fn().mockResolvedValue({ok: true, blob: async () => new Blob(["log text"])});
  vi.stubGlobal("fetch", fetchMock);
  const createObjectURL = vi.fn(() => "blob:runtime-log");
  const revokeObjectURL = vi.fn();
  Object.defineProperty(URL, "createObjectURL", {value: createObjectURL, configurable: true});
  Object.defineProperty(URL, "revokeObjectURL", {value: revokeObjectURL, configurable: true});
  const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  const view = render(<CourseJobHistory slug="cpp"/>);
  const details = screen.getByText("课件生成记录").closest("details")!;
  details.open = true;
  fireEvent(details, new Event("toggle"));
  expect(await screen.findByText(/这次生成没有成功/)).toBeVisible();
  expect(screen.queryByText(/outline_review/)).not.toBeInTheDocument();
  expect(screen.queryByText(/反推引擎/)).not.toBeInTheDocument();
  expect(screen.queryByText(/reverse_review/)).not.toBeInTheDocument();
  expect(screen.queryByText(/review ·/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", {name: "下载运行日志"}));
  await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(
    "/api/course-jobs/failed-technical/runtime-log", {cache: "no-store"},
  ));
  await waitFor(() => expect(click).toHaveBeenCalled());
  expect(createObjectURL).toHaveBeenCalled();
  click.mockRestore();
  view.unmount();
  vi.unstubAllGlobals();
});
