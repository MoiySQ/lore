import { Library } from "lucide-react";
import { Suspense } from "react";
import { GenerateWizard } from "@/components/GenerateWizard";
import { ActionLink, LearningPage } from "@/components/LearningUI";

export default function GeneratePage() {
  return <LearningPage className="courses-desk course-studio">
    <header className="courses-header">
      <div>
        <h1 className="desk-title">AI 开课</h1>
        <p className="workspace-subtitle">从学习目标开始，设计、生成和管理你的课程。</p>
      </div>
      <ActionLink tone="subtle" href="/courses"><Library size={16} aria-hidden="true"/>打开课程库</ActionLink>
    </header>
    <Suspense fallback={<p role="status" className="mt-5 text-sm text-secondary">正在打开 AI 开课…</p>}>
      <GenerateWizard/>
    </Suspense>
  </LearningPage>;
}
