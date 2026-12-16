"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import clsx from "clsx";
import { Cable, Cloud, Info, Palette, Settings } from "lucide-react";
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
  return (
    <div className="settings-layout flex h-full min-w-0">
      <aside className="settings-rail shrink-0 overflow-y-auto border-r bg-[var(--surface-subtle)]">
        <div className="settings-rail-title mb-3 flex h-9 items-center gap-2 px-2 text-sm font-semibold">
          <Settings className="size-4 shrink-0 text-[var(--link)]" aria-hidden="true"/>
          <span>设置</span>
        </div>
        <nav aria-label="设置导航" className="grid gap-1">
          {navItems.filter(item => (capabilities?.sync ?? desktop) || item.href !== "/settings/sync").map((item) => {
            const active = pathname.startsWith(item.href);
            const Icon = item.icon;
            return (
              <Link
                key={item.href}
                href={item.href}
                title={item.label}
                aria-current={active ? "page" : undefined}
                className={clsx(
                  "settings-rail-item flex min-h-10 min-w-0 items-center gap-2.5 rounded-xl px-2.5 text-sm transition-colors",
                  active ? "bg-brand/10 font-semibold text-[var(--link)]" : "hover:bg-[var(--muted)]",
                )}
              >
                <Icon className="size-4 shrink-0" aria-hidden="true" />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>
      </aside>
      <div className="min-w-0 flex-1 overflow-y-auto">{children}</div>
    </div>
  );
}
