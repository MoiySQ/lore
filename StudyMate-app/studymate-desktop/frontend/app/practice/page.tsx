import { Suspense } from "react";
import { CoursesWorkspace } from "@/components/CoursesWorkspace";

export default function PracticePage() {
  return <Suspense fallback={<p role="status" className="grid h-full place-items-center">正在打开答题卡…</p>}>
    <CoursesWorkspace initialSection="practice"/>
  </Suspense>;
}
