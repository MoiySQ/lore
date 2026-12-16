"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowLeft, BookOpen, CheckCircle2 } from "lucide-react";
import { COURSE_CREATE_URL } from "@/lib/courseRoutes";
import { api } from "@/lib/api";
import { useRuntime } from "./Runtime";
import { Action, LearningPage } from "./LearningUI";

const products = [
  {name: "A", price: 100, cost: 85},
  {name: "B", price: 80, cost: 60},
] as const;

export function SampleLesson() {
  const [choice, setChoice] = useState("");
  const [answer, setAnswer] = useState("");
  const [complete, setComplete] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const {shared} = useRuntime();
  useEffect(() => {
    if (!shared) return;
    let active = true;
    api.getSampleProgress().then(result => {if (active && result.complete) setComplete(true);}).catch(() => {});
    return () => {active = false;};
  }, [shared]);
  async function finish() {
    setBusy(true);
    setError("");
    try {
      if (shared) await api.completeSample();
      setComplete(true);
    } catch {
      setError("样课进度尚未同步，请重试。");
    } finally {
      setBusy(false);
    }
  }
  return <LearningPage className="max-w-2xl">
    <article>
      <Link href="/" className="mb-7 inline-flex items-center gap-2 text-sm text-[var(--link)] hover:underline"><ArrowLeft size={16}/>返回首页</Link>
      <p className="mb-3 flex items-center gap-2 text-sm text-[var(--link)]"><BookOpen size={17}/>内置样课 · 约 3 分钟</p>
      <h1 className="text-3xl font-semibold tracking-tight">哪款商品每件赚得更多？</h1>
      <p className="mt-4 leading-7 opacity-80">你在帮一家小店看销售表。先假设表里的成本已经包含所有单件开支。每卖出一件，留下的钱就是售价减去单件成本。</p>
      <table className="mt-6 w-full text-left text-sm">
        <caption className="sr-only">两款商品的每件售价和成本</caption>
        <thead className="bg-[var(--muted)]"><tr><th scope="col" className="p-3">商品</th><th scope="col" className="p-3">售价</th><th scope="col" className="p-3">成本</th></tr></thead>
        <tbody>{products.map(item => <tr className="border-b border-[var(--border)]" key={item.name}>
          <th scope="row" className="p-3 font-medium">{item.name}</th><td className="p-3">{item.price} 元</td><td className="p-3">{item.cost} 元</td>
        </tr>)}</tbody>
      </table>
      <section className="mt-8 rounded-2xl border border-[var(--border)] bg-[var(--surface-card)] p-5">
        {complete ? <>
          <h2 className="flex items-center gap-2 text-lg font-semibold"><CheckCircle2 size={20}/>样课已完成</h2>
          <p className="my-4 text-sm leading-6">你从售价和成本算出了单件利润，并比较了两款商品。接下来可以用 AI 为自己的目标开课。</p>
          <Link href={COURSE_CREATE_URL} className="text-sm font-medium text-[var(--link)] hover:underline">为自己的目标开课</Link>
          <Link href="/" className="ml-5 text-sm font-medium text-[var(--link)] hover:underline">回到首页</Link>
        </> : <form onSubmit={event => {event.preventDefault(); if (choice) setAnswer(choice);}}>
          <fieldset disabled={answer === "B"}>
            <legend className="mb-3 text-lg font-semibold">选一个答案</legend>
            <div className="mb-4 flex flex-wrap gap-3">
              {products.map(item => <label key={item.name} className="flex cursor-pointer items-center gap-2 rounded-lg border border-[var(--border)] px-4 py-3 text-sm">
                <input type="radio" name="sample-product" checked={choice === item.name}
                  onChange={() => {setChoice(item.name); setAnswer("");}}/>商品 {item.name}
              </label>)}
            </div>
          </fieldset>
          <div aria-live="polite" className="mb-4 text-sm leading-6">
            {answer === "A" && <p>再试一次。售价更高的商品也可能有更高的成本。先算 100 减 85，再算 80 减 60。</p>}
            {answer === "B" && <p>答对了。A 每件赚 15 元，B 每件赚 20 元。即使 B 售价更低，每卖出一件也会多赚 5 元。</p>}
          </div>
          {answer === "B" ? <Action type="button" busy={busy} onClick={() => void finish()}>完成样课</Action> : <Action type="submit" disabled={!choice}>检查答案</Action>}
        </form>}
        {error && <p role="alert" className="mt-3 text-sm text-red-600">{error}</p>}
      </section>
    </article>
  </LearningPage>;
}
