import pkg from "../../package.json";

export function AboutView() {
  return (
    <div className="settings-content max-w-2xl">
      <div>
        <h1 className="settings-title mb-1">关于 Lore</h1>
        <p className="mb-6 text-sm opacity-60">本机学习空间，支持连接 WebDAV 同步课程与作答。</p>

        <div className="flex flex-col gap-4">
          <section
            className="rounded-2xl border p-5"
            style={{ borderColor: "var(--border)" }}
          >
            <h2 className="mb-2 text-sm font-semibold">界面版本</h2>
            <p className="text-sm">
              Lore <span className="font-mono text-brand">v{pkg.version}</span>
            </p>
          </section>
        </div>
      </div>
    </div>
  );
}
