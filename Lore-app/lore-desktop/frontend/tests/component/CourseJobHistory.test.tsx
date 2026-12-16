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
