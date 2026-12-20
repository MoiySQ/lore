"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Cable, Cloud, Info, Palette } from "lucide-react";
import { useRuntime } from "@/components/Runtime";

const navItems = [
  { href: "/settings/providers", label: "模型提供商", icon: Cable },
  { href: "/settings/theme", label: "外观与主题", icon: Palette },
  { href: "/settings/sync", label: "云同步", icon: Cloud },
  { href: "/settings/about", label: "关于", icon: Info },
];

export default function SettingsLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const pathname = usePathname();
  const {desktop, capabilities} = useRuntime();
  const items = navItems.filter(item => (capabilities?.sync ?? desktop) || item.href !== "/settings/sync");
  const current = items.find(item => pathname.startsWith(item.href));
  return (
    <div className="h-full min-w-0 overflow-y-auto">
      <div className="settings-layout course-studio mx-auto">
        <header className="courses-header">
          <h1 className="desk-title">设置</h1>
        </header>
        <nav aria-label="设置导航" className="course-studio-nav settings-nav">
          {items.map((item) => {
            const active = item === current;
            const Icon = item.icon;
            return (
              <Link
                key={item.href}
                href={item.href}
                title={item.label}
                aria-current={active ? "page" : undefined}
              >
                <Icon className="size-4 shrink-0" aria-hidden="true" />
                {item.label}
              </Link>
            );
          })}
        </nav>
        {children}
      </div>
    </div>
  );
}
