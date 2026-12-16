import Link from "next/link";
import {House, GraduationCap, MessagesSquare, RotateCcw, Settings} from "lucide-react";
import type {ReactNode} from "react";
import {Sidebar} from "./Sidebar";

const studyLinks = [
  {href: "/", label: "首页", icon: House},
  {href: "/courses", label: "我的课程", icon: GraduationCap},
  {href: "/chat", label: "对话", icon: MessagesSquare},
  {href: "/misconceptions", label: "概念本", icon: RotateCcw},
  {href: "/settings/providers", label: "设置", icon: Settings},
];

export function AppShell({children}: {children: ReactNode}) {
  return <div className="app-shell flex h-dvh w-full">
    <Sidebar/>
    <nav aria-label="学习导航" className="study-rail">
      {studyLinks.map(({href, label, icon: Icon}) => <Link key={href} href={href} aria-label={label} title={label}>
        <Icon size={19} aria-hidden="true"/>
      </Link>)}
    </nav>
    <main id="main-content" className="min-w-0 flex-1 overflow-hidden">{children}</main>
  </div>;
}
