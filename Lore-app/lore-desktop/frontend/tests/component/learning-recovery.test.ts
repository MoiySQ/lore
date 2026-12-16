import {act, renderHook} from "@testing-library/react";
import {afterEach, expect, test, vi} from "vitest";
import {api} from "@/lib/api";
import {useCourseJobPolling} from "@/lib/useCourseJobPolling";
import {usePracticeDraft} from "@/lib/usePracticeDraft";

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
  localStorage.clear();
});

function monitor() {
  const revision = {current: 0};
  const lock = {current: false};
  const latest = {current: null};
  const receive = vi.fn();
  const hook = renderHook(() => useCourseJobPolling(true, revision, lock, latest, receive));
  return {...hook, receive};
}

test("a transient initial outage recovers without focus and idle polling stops", async () => {
  vi.useFakeTimers();
  const get = vi.spyOn(api, "getCourseJob").mockRejectedValueOnce(Error("offline")).mockResolvedValue(null);
  const {receive} = monitor();
  await act(() => vi.advanceTimersByTimeAsync(30_000));
  expect(receive).toHaveBeenCalledWith(null);
  expect(get).toHaveBeenCalledTimes(2);
});

test("an idle outage has a finite retry budget and unmount cancels pending retries", async () => {
  vi.useFakeTimers();
  const get = vi.spyOn(api, "getCourseJob").mockRejectedValue(Error("offline"));
  const {unmount} = monitor();
  await act(() => vi.advanceTimersByTimeAsync(60_000));
  expect(get).toHaveBeenCalledTimes(4);
  await act(async () => {window.dispatchEvent(new Event("focus"));});
  unmount();
  await act(() => vi.advanceTimersByTimeAsync(60_000));
  expect(get).toHaveBeenCalledTimes(5);
});

test("a stalled lookup is aborted and retried, and unmount aborts the next lookup", async () => {
  vi.useFakeTimers();
  const get = vi.spyOn(api, "getCourseJob").mockImplementation(signal =>
    new Promise((_, reject) => signal.addEventListener("abort", () => reject(signal.reason))));
  const {unmount} = monitor();
  await act(() => vi.advanceTimersByTimeAsync(12_000));
  expect(get).toHaveBeenCalledTimes(2);
  expect(get.mock.calls[0][0].aborted).toBe(true);
  unmount();
  expect(get.mock.calls[1][0].aborted).toBe(true);
});

test("adopting another submission also replaces the previous grading result", () => {
  const initialProps = {
    slug: "fixture", nodeId: "first", workspace: null, version: "v1", question: "q", outdated: false,
    remoteDraft: {revision: 1, value: ""},
    remoteResult: {operation: "old", answer: "A", feedback: {correct: false, option: 0}},
  };
  const {result, rerender} = renderHook(usePracticeDraft, {initialProps});
  act(() => result.current.change("local"));
  const remoteResult = {operation: "new", answer: "B", feedback: {correct: true, option: 1}};
  rerender({...initialProps, remoteDraft: {revision: 2, value: ""}, remoteResult});
  expect(result.current.conflict?.revision).toBe(2);
  expect(result.current.result).toEqual(initialProps.remoteResult);
  act(() => result.current.adoptRemote());
  expect(result.current.value).toBe("");
  expect(result.current.result).toEqual(remoteResult);
  expect(result.current.dirty).toBe(false);
});

test("a write conflict waits for the matching practice snapshot before showing feedback", async () => {
  const initialProps = {
    slug: "fixture", nodeId: "first", workspace: null, version: "v1", question: "q", outdated: false,
    remoteDraft: {revision: 1, value: ""},
    remoteResult: {operation: "old", answer: "A", feedback: null},
  };
  const {result, rerender} = renderHook(usePracticeDraft, {initialProps});
  const remoteDraft = {revision: 2, value: ""};
  vi.spyOn(api, "savePracticeDraft").mockResolvedValue({...remoteDraft, conflict: true});
  act(() => result.current.change("local"));
  await act(() => result.current.save(false));
  act(() => result.current.adoptRemote());
  expect(result.current.result).toBeUndefined();
  const remoteResult = {operation: "new", answer: "B", feedback: null};
  rerender({...initialProps, remoteDraft, remoteResult});
  expect(result.current.result).toEqual(remoteResult);
});
