import pkg from "../../package.json";

export function AboutView() {
  return (
    <div className="settings-content max-w-2xl">
      <div>
        <h1 className="settings-title mb-1">关于 Lore</h1>
        <p className="mb-6 text-sm text-secondary">本机 AI 学习工作台。课程、课件、作答和配置由本地服务管理。</p>

        <div className="flex flex-col gap-4">
          <section
            className="rounded-xl border bg-[var(--surface-card)] p-5"
            style={{ borderColor: "var(--border)" }}
          >
            <h2 className="mb-2 text-sm font-semibold">应用版本</h2>
            <p className="text-sm">
              Lore <span className="font-mono text-brand">v{pkg.version}</span>
            </p>
          </section>
          <section className="rounded-xl border bg-[var(--surface-card)] p-5">
            <h2 className="mb-2 text-sm font-semibold">应用能力</h2>
            <dl className="space-y-2 text-sm">
              <div className="flex justify-between gap-2"><dt className="text-secondary">课程与学习数据</dt><dd>本机存储</dd></div>
              <div className="flex justify-between gap-2"><dt className="text-secondary">AI 连接</dt><dd>自定义模型提供商</dd></div>
              <div className="flex justify-between gap-2"><dt className="text-secondary">跨设备同步</dt><dd>WebDAV</dd></div>
            </dl>
          </section>
        </div>
      </div>
    </div>
  );
}
