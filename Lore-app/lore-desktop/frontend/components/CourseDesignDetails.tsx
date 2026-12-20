import {useState} from "react";
import type { CourseDesign, DomainProfile, LearningContract, VerificationMode } from "@/lib/learning";

const verificationLabels: Record<VerificationMode, string> = {
  exact_result: "精确结果", tolerance_result: "数值容差", choice: "选择判断",
  artifact_evidence: "作品证据", rubric: "评分标准", hybrid: "组合验收",
};

export function DomainDetails({domain}: {domain: DomainProfile}) {
  return <details className="my-3 rounded-xl border px-3 py-2">
    <summary className="min-h-8 cursor-pointer content-center text-sm font-medium">领域与验收策略</summary>
    <div className="space-y-1 text-sm">
      <p>交付成果 · {domain.artifact_mode}</p>
      <p>验收方式 · {verificationLabels[domain.verification_mode]}</p>
      {!!domain.toolchain.length && <p>工具环境 · {domain.toolchain.join("、")}</p>}
      <p>优先资料 · {domain.source_policy.join("、")}</p>
    </div>
  </details>;
}

export function ContractDetails({contract}: {contract: LearningContract}) {
  const fields = [
    ["已具备", contract.known],
    ["必须完成", contract.must_have],
    ["验收标准", contract.acceptance],
    ["限制", contract.constraints],
    ["待确认的假设", contract.assumptions],
    ["本课程范围之外", contract.out_of_scope],
  ] as const;
  return <details className="my-3 rounded-xl border px-3 py-2">
    <summary className="min-h-8 cursor-pointer content-center text-sm font-medium">学习契约</summary>
    <p className="text-sm leading-6">{contract.deliverable}</p>
    <p className="my-1 text-xs text-secondary">{contract.environment} · {contract.minutes_per_lesson} 分钟/节
      {contract.lessons ? ` · ${contract.lessons} 节` : ""}</p>
    {fields.map(([label, values]) => !!values.length && <div key={label} className="my-2 text-sm">
      <p className="font-medium">{label}</p>
      <ul className="list-disc space-y-1 pl-5 text-secondary">{values.map((value, i) => <li key={i}>{value}</li>)}</ul>
    </div>)}
  </details>;
}

export function ContractEditor({contract, save}: {
  contract: LearningContract;
  save: (contract: LearningContract) => Promise<number>;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(contract);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const fields = [
    ["known", "已具备的知识"],
    ["acceptance", "最终验收标准"],
    ["constraints", "限制"],
    ["assumptions", "假设"],
    ["out_of_scope", "课程范围之外"],
  ] as const;
  async function submit() {
    setBusy(true);
    setError("");
    try {
      const count = await save(draft);
      setMessage(count ? `已保存，${count} 节受影响的课件需要重新准备。` : "学习契约已保存。");
      setEditing(false);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "保存失败，请重试。");
    } finally {
      setBusy(false);
    }
  }
  return <div className="my-3 text-sm">
    {!editing ? <button className="rounded-lg border px-3 py-2" onClick={() => {
      setDraft(contract); setError(""); setMessage(""); setEditing(true);
    }}>修改学习契约</button> : <form className="space-y-3 rounded-xl border p-3" onSubmit={event => {
      event.preventDefault(); void submit();
    }}>
      <p className="text-secondary">修改学习环境和验收细节后，受影响的课件需要重新准备。成果方向或课程跨度改变时需重新规划。</p>
      <label className="block">学习环境
        <input className="mt-1 w-full rounded border bg-transparent p-2" required value={draft.environment}
          onChange={event => setDraft({...draft, environment: event.target.value})}/>
      </label>
      <label className="block">每课分钟数
        <input className="ml-2 w-24 rounded border bg-transparent p-2" type="number" min={1} max={1440}
          required value={draft.minutes_per_lesson}
          onChange={event => setDraft({...draft, minutes_per_lesson: Number(event.target.value)})}/>
      </label>
      {fields.map(([field, label]) => <label className="block" key={field}>{label}（每行一项）
        <textarea className="mt-1 w-full rounded border bg-transparent p-2" rows={3}
          defaultValue={contract[field].join("\n")}
          onChange={event => setDraft(current => ({...current,
            [field]: event.target.value.split("\n").map(line => line.trim()).filter(Boolean),
          }))}/>
      </label>)}
      <div className="flex gap-2">
        <button className="rounded-lg border px-3 py-2" type="submit" disabled={busy}>{busy ? "保存中" : "保存修改"}</button>
        <button className="rounded-lg px-3 py-2" type="button" disabled={busy} onClick={() => setEditing(false)}>取消</button>
      </div>
    </form>}
    {error && <p role="alert" className="mt-2 text-red-500">{error}</p>}
    {message && <p role="status" className="mt-2 text-secondary">{message}</p>}
  </div>;
}

export function CourseDesignDetails({project, capabilities, milestones}: Pick<CourseDesign, "project" | "capabilities" | "milestones">) {
  const capabilityNames = new Map(capabilities.map(cap => [cap.id, cap.name]));
  const stagesStart = [1];
  for (const stage of milestones) stagesStart.push(stagesStart[stagesStart.length - 1] + stage.lessons.length);
  return <>
    <details className="my-3 rounded-xl border px-3 py-2">
      <summary className="min-h-8 cursor-pointer content-center text-sm font-medium">阶段成果 · {milestones.length} 个阶段</summary>
      <ol className="divide-y text-sm">{milestones.map((stage, index) => {
        const start = stagesStart[index];
        const end = start + stage.lessons.length - 1;
        return <li key={stage.id} className="space-y-1 py-2">
          <div className="flex flex-wrap items-baseline justify-between gap-x-3">
            <p className="font-medium">{stage.deliverable}</p>
            <span className="text-xs tabular-nums text-secondary">第 {start === end ? start : `${start}–${end}`} 节</span>
          </div>
          <p className="text-secondary">陌生情境 · {stage.variant}</p>
          <ul className="list-disc pl-5">{stage.evidence.map((item, i) => <li key={i}>{item}</li>)}</ul>
        </li>;
      })}</ol>
    </details>
    <details className="my-3 rounded-xl border px-3 py-2">
      <summary className="min-h-8 cursor-pointer content-center text-sm font-medium">能力与依赖 · {capabilities.length} 项</summary>
      <ul className="space-y-3 text-sm">{capabilities.map(cap => <li key={cap.id}>
        <p className="font-medium">{cap.name}</p><p>{cap.evidence}</p>
        <p className="text-xs text-secondary">验收 · {verificationLabels[cap.verification]}</p>
        <p className="text-xs text-secondary">迁移 · {cap.transfer}</p>
        {!!cap.requires.length && <p className="text-xs text-secondary">前置 · {cap.requires.map(id => capabilityNames.get(id) ?? id).join("、")}</p>}
      </li>)}</ul>
    </details>
    <details className="my-3 rounded-xl border px-3 py-2">
      <summary className="min-h-8 cursor-pointer content-center text-sm font-medium">作品结构与约定</summary>
      {!!project.files.length && <ul className="list-disc pl-5 text-sm">{project.files.map(file => <li key={file}>{file}</li>)}</ul>}
      {project.interfaces.map(item => <div key={item.id} className="my-2 text-sm">
        <p className="font-medium">{item.name}</p><p>{item.input} → {item.output}</p><p className="text-xs text-secondary">{item.error_policy}</p>
      </div>)}
      {project.formats.map(item => <div key={item.id} className="my-2 text-sm">
        <p className="font-medium">{item.name}</p><p>{item.fields.join("、")}</p>
      </div>)}
    </details>
  </>;
}
