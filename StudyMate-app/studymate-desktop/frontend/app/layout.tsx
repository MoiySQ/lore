import type { Metadata } from "next";
import "./globals.css";
import { CourseStudio } from "@/components/CourseStudio";
import { RuntimeGate } from "@/components/Runtime";
import { AppShell } from "@/components/AppShell";
import { ThemeProvider } from "@/lib/theme";
import { WorkspaceProvider } from "@/lib/workspace";

export const metadata: Metadata = {
  title: "StudyMate",
  description: "你的 AI 学习搭档：定计划、讲知识、做项目",
  icons: { icon: "/icon-192.png" },
};

// 首帧前写入 data-theme 与 data-palette：localStorage 优先，默认蓝色调色板
const themeInit =
  "(function(){try{" +
  "var p=localStorage.getItem('studymate-palette')||'blue';" +
  "document.documentElement.dataset.palette=p;" +
  "var t=localStorage.getItem('studymate-theme');" +
  "if(t!=='light'&&t!=='dark'){t=window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light';}" +
  "document.documentElement.dataset.theme=t;" +
  "}catch(e){}})()";

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="zh-CN" data-account="shared" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeInit }} />
      </head>
      <body>
        <ThemeProvider>
        <RuntimeGate>
        <WorkspaceProvider>
          <CourseStudio>
            <AppShell>{children}</AppShell>
          </CourseStudio>
        </WorkspaceProvider>
        </RuntimeGate>
        </ThemeProvider>
      </body>
    </html>
  );
}
