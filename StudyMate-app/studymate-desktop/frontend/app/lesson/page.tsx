import { Suspense } from "react";
import { CoursesWorkspace } from "@/components/CoursesWorkspace";

export default function LessonPage() {
  return (
    <Suspense
      fallback={
        <div className="flex h-full items-center justify-center text-sm opacity-50">
          加载中…
        </div>
      }
    >
      <CoursesWorkspace initialSection="reading"/>
    </Suspense>
  );
}
