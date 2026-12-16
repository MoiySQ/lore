export default function Loading() {
  return <div role="status" aria-label="正在切换页面" className="mx-auto max-w-4xl p-8">
    <div aria-hidden="true" className="animate-pulse space-y-6">
      <div className="h-8 w-36 rounded-lg bg-[var(--muted)]"/>
      <div className="h-44 rounded-2xl bg-[var(--muted)]"/>
    </div>
    <span className="sr-only">正在切换页面…</span>
  </div>;
}
