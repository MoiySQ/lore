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
    let disposed = false;
    let request: AbortController | undefined;
    let timer: number;
    let failures = 0;
    async function poll() {
      if (disposed || request) return;
      window.clearTimeout(timer);
      if (document.hidden) return;
      const controller = new AbortController();
      request = controller;
      const timeout = window.setTimeout(() => controller.abort(), 10_000);
      const started = revision.current;
      try {
        const result = await api.getCourseJob(controller.signal);
        if (disposed || started !== revision.current || lock.current) return;
        failures = 0;
        setPollUnavailable(false);
        receiveRef.current(result);
      } catch {
        if (disposed || started !== revision.current || lock.current) return;
        failures++;
        if (activeCourseJob(latest.current?.status)) setPollUnavailable(true);
      } finally {
        window.clearTimeout(timeout);
        request = undefined;
        if (!disposed) {
          if (activeCourseJob(latest.current?.status)) timer = window.setTimeout(poll, 1600);
          else if (failures > 0 && failures <= 3) timer = window.setTimeout(poll, 1600 * 2 ** (failures - 1));
        }
      }
    }
    void poll();
    const focus = () => {
      if (document.hidden) return;
      failures = 0;
      void poll();
    };
    document.addEventListener("visibilitychange", focus);
    window.addEventListener("focus", focus);
    window.addEventListener("studymate-course-job", focus);
    return () => {
      disposed = true;
      request?.abort();
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", focus);
      window.removeEventListener("focus", focus);
      window.removeEventListener("studymate-course-job", focus);
    };
  }, [shared, revision, lock, latest]);
  return pollUnavailable;
}
