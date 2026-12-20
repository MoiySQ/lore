import type {ReactNode} from "react";
import {SessionSidebarProvider, Sidebar} from "./Sidebar";

export function AppShell({children}: {children: ReactNode}) {
  return <SessionSidebarProvider><div className="app-shell flex h-dvh w-full">
    <Sidebar/>
    <main id="main-content" className="min-w-0 flex-1 overflow-hidden">{children}</main>
  </div></SessionSidebarProvider>;
}
