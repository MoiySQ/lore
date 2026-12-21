import type {ReactNode} from "react";
import {SessionSidebarProvider, Sidebar} from "./Sidebar";

export function AppShell({children}: {children: ReactNode}) {
  return <SessionSidebarProvider><div className="app-shell flex h-dvh w-full">
    <a className="skip-link" href="#main-content">跳到主要内容</a>
    <Sidebar/>
    <main id="main-content" tabIndex={-1} className="min-w-0 flex-1 overflow-hidden">{children}</main>
  </div></SessionSidebarProvider>;
}
