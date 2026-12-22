"use client";

import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { CourseQualityResponse } from "@/lib/types";

/**
 * 课程质量报告：打开时才按需请求后端只读接口，不调用大模型。
 *
 * 报告是结构与抽样正文/练习的启发式评分，用于人工复核时定位薄弱环节；
 * 它不等于真实学习效果认证，也不能替代对课程内容的逐课审读。
 */
export function CourseQualityReport({ slug, workspace, revision }: {
  slug: string;
  workspace?: string | null;
  revision: number;
}) {
  const [response, setResponse] = useState<CourseQualityResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setResponse(await api.getCourseQuality(slug, workspace));
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "无法读取课程质量报告，请稍后重试。");
    } finally {
      setLoading(false);
    }
  }, [slug, workspace]);

  useEffect(() => {
    setResponse(null);
    setError("");
  }, [slug, workspace, revision]);

  const report = response?.available ? response.quality : null;

  return (
    <details
      className="my-3 rounded-xl border px-3 py-2"
      data-testid="course-quality-report"
      onToggle={event => {
        if (event.currentTarget.open && !response && !loading) void load();
      }}
    >
      <summary className="min-h-8 cursor-pointer content-center text-sm font-medium">
        课程质量报告（按需检查）
      </summary>
      <div className="space-y-3 text-sm">
        <p className="text-secondary">
          按结构、目标覆盖、顺序、实践与抽样正文/练习评分，不调用大模型。它只是人工复核的线索，不代表真实学习效果认证；
          纸笔或纯文本课程无法自动执行验证，其实操证据会标记为“未验证”。
        </p>
        {loading && <p aria-live="polite" className="text-secondary">正在检查课程结构、正文与练习…</p>}
        {error && <p role="alert" className="text-red-600">{error}</p>}
        {response && !response.available && <p className="text-secondary">该课程没有课程事实模型（可能是旧版链路生成），暂无质量报告。</p>}
        {report && <>
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <strong className="text-lg" data-testid="course-quality-score">{report.score.toFixed(1)} 分</strong>
            <span className={report.status === "passed" ? "text-green-700" : "text-amber-700 dark:text-amber-300"}
              data-testid="course-quality-status">
              {report.status === "passed" ? "通过" : "需要复核"}
            </span>
            <span className="text-secondary">
              已检查 {report.checked_lessons} 课 · 抽样 {report.sample_size} 课 · 版本 {report.version}
            </span>
          </div>
          {!!report.hard_problems.length && <ul className="list-disc space-y-1 pl-5 text-red-600" data-testid="course-quality-hard">
            {report.hard_problems.map(problem => <li key={problem}>{problem}</li>)}
          </ul>}
          <ul className="space-y-2" data-testid="course-quality-dimensions">
            {report.dimensions.map(dimension => <li key={dimension.id}>
              <div className="flex flex-wrap justify-between gap-2">
                <span>{dimension.title}</span>
                <span className={dimension.status === "passed" ? "text-green-700"
                  : dimension.status === "review" ? "text-amber-700 dark:text-amber-300" : "text-secondary"}>
                  {dimension.score === null ? "未评估" : `${dimension.score.toFixed(1)} 分`}
                  {dimension.status === "review" ? " · 待改进" : ""}
                </span>
              </div>
              {!!dimension.problems.length && <ul className="mt-1 list-disc space-y-1 pl-5 text-xs text-red-600">
                {dimension.problems.map(problem => <li key={problem}>{problem}</li>)}
              </ul>}
              {!!dimension.evidence.length && <p className="mt-1 text-xs text-secondary">{dimension.evidence.join(" · ")}</p>}
            </li>)}
          </ul>
          <button type="button" onClick={() => void load()} disabled={loading}
            className="text-sm text-[var(--link)] hover:underline disabled:opacity-50">重新检查</button>
        </>}
      </div>
    </details>
  );
}
