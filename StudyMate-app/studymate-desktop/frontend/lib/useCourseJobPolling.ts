"use client";

import {useEffect, useRef, useState, type RefObject} from "react";
import {api} from "./api";
import type {CourseJob} from "./learning";

export const activeCourseJob = (status?: CourseJob["status"]) =>
  status === "queued" || status === "running" || status === "cancelling";

export function useCourseJobPolling(
  shared: boolean,
  revision: RefObject<number>,
  lock: RefObject<boolean>,
  latest: RefObject<CourseJob | null>,
  receive: (result: CourseJob | null) => void,
) {
  const [pollUnavailable, setPollUnavailable] = useState(false);
  const receiveRef = useRef(receive);
  useEffect(() => {receiveRef.current = receive;});
  useEffect(() => {
    if (!shared) return;
    const controller = new AbortController();
    let timer: number;
    let polling = false;
    async function poll() {
      if (controller.signal.aborted || polling) return;
      window.clearTimeout(timer);
      if (document.hidden) return;
      polling = true;
      const started = revision.current;
      try {
        const result = await api.getCourseJob(controller.signal);
        if (!controller.signal.aborted) setPollUnavailable(false);
        if (started === revision.current && !lock.current && !controller.signal.aborted) receiveRef.current(result);
      } catch {
        if (!controller.signal.aborted && activeCourseJob(latest.current?.status)) setPollUnavailable(true);
      } finally {
        polling = false;
        if (!controller.signal.aborted && activeCourseJob(latest.current?.status)) {
          timer = window.setTimeout(poll, 1600);
        }
      }
    }
    void poll();
    const focus = () => {if (!document.hidden) void poll();};
    document.addEventListener("visibilitychange", focus);
    window.addEventListener("focus", focus);
    window.addEventListener("studymate-course-job", focus);
    return () => {
      controller.abort(); window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", focus);
      window.removeEventListener("focus", focus);
      window.removeEventListener("studymate-course-job", focus);
    };
  }, [shared, revision, lock, latest]);
  return pollUnavailable;
}
