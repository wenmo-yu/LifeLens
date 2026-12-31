"use client";

import { useState } from "react";
import { ArrowRight, Check, RotateCcw, Sparkles } from "lucide-react";

import { demoStory } from "@/lib/demo-story";

const steps = [
  { id: "record", no: "01", label: "写下记录" },
  { id: "evidence", no: "02", label: "确认证据" },
  { id: "plan", no: "03", label: "安排容量" },
  { id: "actual", no: "04", label: "记录投入" },
  { id: "review", no: "05", label: "周期复盘" },
] as const;

type StepId = (typeof steps)[number]["id"];

export function DemoWalkthrough() {
  const [step, setStep] = useState<StepId>("record");
  const [selectedRecord, setSelectedRecord] = useState<string>(demoStory.records[1].id);
  const [confirmed, setConfirmed] = useState<Record<string, boolean>>(() =>
    Object.fromEntries(demoStory.candidates.map((c) => [c.id, c.defaultConfirmed])),
  );
  const [capacity, setCapacity] = useState<number>(600);
  const [actual, setActual] = useState<number>(45);
  const [showExport, setShowExport] = useState(false);

  const plannedTotal = demoStory.actions.reduce((acc, a) => acc + a.planned, 0);
  // 与周账本口径一致：已花时间 + 各行动剩余预留 = 已占用容量，真实投入不重复扣减
  const reserved = demoStory.actions.reduce(
    (acc, a, index) => acc + Math.max(a.planned - (index === 0 ? actual : 0), 0),
    0,
  );
  const remaining = capacity - actual - reserved;
  const overCapacity = remaining < 0;
  const confirmedCount = Object.values(confirmed).filter(Boolean).length;
  const activeIndex = steps.findIndex((s) => s.id === step);

  const reset = () => {
    setStep("record");
    setSelectedRecord(demoStory.records[1].id);
    setConfirmed(Object.fromEntries(demoStory.candidates.map((c) => [c.id, c.defaultConfirmed])));
    setCapacity(600);
    setActual(45);
    setShowExport(false);
  };

  const markdown = [
    "# 本周复盘 · 示例",
    "",
    `- 已确认证据：${confirmedCount} / ${demoStory.candidates.length} 条`,
    `- 周容量：${capacity} 分钟`,
    `- 计划预留：${plannedTotal} 分钟`,
    `- 真实投入：${actual} 分钟`,
    `- 仍可安排：${Math.max(0, remaining)} 分钟${overCapacity ? "（当前已超额，需先调整计划）" : ""}`,
    "",
    "观察与调整均来自本人记录，可回溯到具体来源版本。",
  ].join("\n");

  return (
    <section className="rounded-3xl border border-border bg-card p-5 shadow-[var(--shadow-xs)] sm:p-7">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <span className="font-mono text-[10.5px] font-semibold tracking-[0.16em] text-primary uppercase">
            INTERACTIVE WALKTHROUGH / 可操作示例
          </span>
          <h2 className="mt-2 text-[22px] font-extrabold tracking-[-0.025em] sm:text-[26px]">
            用五步走完一条真实链路
          </h2>
        </div>
        <button
          type="button"
          onClick={reset}
          className="inline-flex items-center gap-1.5 rounded-xl border border-border bg-secondary px-3 py-2 text-[12px] font-semibold text-muted-foreground hover:border-primary/40 hover:text-primary"
        >
          <RotateCcw className="size-3.5" /> 重置示例
        </button>
      </div>

      <div role="tablist" aria-label="示例步骤" className="mt-6 grid grid-cols-2 gap-2 sm:grid-cols-5">
        {steps.map((item, index) => (
          <button
            key={item.id}
            type="button"
            role="tab"
            aria-selected={step === item.id}
            onClick={() => setStep(item.id)}
            className={`rounded-xl border px-3 py-2.5 text-left transition-colors ${
              step === item.id
                ? "border-primary/60 bg-primary/12 text-ink"
                : index < activeIndex
                  ? "border-border bg-secondary/70 text-muted-foreground"
                  : "border-border bg-transparent text-faint hover:border-primary/30"
            }`}
          >
            <span className="block font-mono text-[10px] font-semibold tracking-[0.14em] text-primary">
              {item.no}
            </span>
            <span className="mt-0.5 block text-[12.5px] font-bold">{item.label}</span>
          </button>
        ))}
      </div>

      <div className="mt-5 rounded-2xl border border-border bg-secondary/50 p-5 sm:p-6">
        {step === "record" && (
          <div>
            <p className="text-[13px] leading-[1.75] text-muted-foreground">
              点击一条记录，把它作为本次确认的证据来源。每条记录都保留日期与来源说明，不会被自动改写。
            </p>
            <div className="mt-4 grid gap-3">
              {demoStory.records.map((rec) => (
                <button
                  key={rec.id}
                  type="button"
                  aria-pressed={selectedRecord === rec.id}
                  onClick={() => setSelectedRecord(rec.id)}
                  className={`block w-full min-w-0 max-w-full rounded-xl border p-4 text-left whitespace-normal break-words transition-colors ${
                    selectedRecord === rec.id
                      ? "border-primary/60 bg-primary/8"
                      : "border-border bg-card hover:border-primary/35"
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-[11px] text-primary">{rec.date}</span>
                    <span className="text-[11px] text-faint">{rec.source}</span>
                  </div>
                  <p className="mt-2 text-[13px] leading-[1.75] text-ink-2">{rec.body}</p>
                </button>
              ))}
            </div>
            <p className="mt-4 text-[11.5px] text-faint">
              当前选中：{demoStory.records.find((r) => r.id === selectedRecord)?.source}
            </p>
          </div>
        )}

        {step === "evidence" && (
          <div>
            <p className="text-[13px] leading-[1.75] text-muted-foreground">
              候选陈述必须逐条确认或拒绝。拒绝泛化推断不会删除原始记录，只是不让它进入个人档案。
            </p>
            <div className="mt-4 grid gap-3">
              {demoStory.candidates.map((item) => (
                <div key={item.id} className="rounded-xl border border-border bg-card p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-[10.5px] text-primary">{item.evidenceId}</span>
                    <div className="flex gap-2">
                      <button
                        type="button"
                        aria-pressed={confirmed[item.id]}
                        onClick={() => setConfirmed((prev) => ({ ...prev, [item.id]: !prev[item.id] }))}
                        className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11.5px] font-bold ${
                          confirmed[item.id]
                            ? "border-[#c9f27a]/45 bg-[#c9f27a]/12 text-[#c9f27a]"
                            : "border-border bg-secondary text-faint hover:text-ink"
                        }`}
                      >
                        <Check className="size-3" /> {confirmed[item.id] ? "已确认" : "确认"}
                      </button>
                    </div>
                  </div>
                  <p className="mt-2 text-[13.5px] font-semibold text-ink">{item.text}</p>
                  <p className="mt-2 text-[11.5px] text-faint">
                    来源：{item.source}
                    {item.note ? ` · ${item.note}` : ""}
                  </p>
                </div>
              ))}
            </div>
            <p className="mt-4 text-[12px] text-muted-foreground">
              已确认 <strong className="text-[#c9f27a]">{confirmedCount}</strong> 条 · 拒绝{" "}
              <strong className="text-ink">{demoStory.candidates.length - confirmedCount}</strong> 条
            </p>
          </div>
        )}

        {step === "plan" && (
          <div>
            <p className="text-[13px] leading-[1.75] text-muted-foreground">
              拖动周容量，观察计划是否超额。保存时服务会重读容量与目标版本，超额会要求重新选择。
            </p>
            <div className="mt-4 grid gap-4 md:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
              <div className="rounded-xl border border-border bg-card p-4">
                <label htmlFor="demo-capacity" className="text-[12px] font-bold text-ink">
                  本周可用容量：<span className="text-primary tabular-nums">{capacity} 分钟</span>
                </label>
                <input
                  id="demo-capacity"
                  type="range"
                  min={300}
                  max={900}
                  step={30}
                  value={capacity}
                  onChange={(e) => setCapacity(Number(e.target.value))}
                  className="mt-4 w-full accent-[#ff6a3d]"
                />
                <div className="mt-2 flex justify-between font-mono text-[10.5px] text-faint">
                  <span>300</span><span>600</span><span>900</span>
                </div>
                <div className="mt-4 border-t border-border pt-3 text-[12px] leading-[1.7] text-muted-foreground">
                  计划预留 <strong className="text-ink tabular-nums">{plannedTotal}</strong> 分钟，
                  真实投入 <strong className="text-ink tabular-nums">{actual}</strong> 分钟，
                  仍可安排{" "}
                  <strong className={overCapacity ? "text-[#ff8b7a] tabular-nums" : "text-[#c9f27a] tabular-nums"}>
                    {remaining} 分钟
                  </strong>
                  。
                </div>
                {overCapacity && (
                  <p className="mt-3 rounded-lg border border-[#ff8b7a]/40 bg-[#ff8b7a]/10 px-3 py-2 text-[11.5px] text-[#ff8b7a]">
                    当前已超出周容量，需要先缩减行动或调整容量才能保存。
                  </p>
                )}
              </div>
              <div className="rounded-xl border border-border bg-card p-4">
                <span className="font-mono text-[10.5px] text-primary uppercase">THIS WEEK&apos;S ACTIONS</span>
                <div className="mt-3 grid gap-2.5">
                  {demoStory.actions.map((act, index) => (
                    <div
                      key={act.id}
                      className="flex items-center justify-between gap-3 rounded-lg border border-border bg-secondary/60 px-3 py-2.5"
                    >
                      <span className="text-[12.5px] font-semibold text-ink">
                        <span className="mr-2 font-mono text-[10.5px] text-primary">0{index + 1}</span>
                        {act.title}
                      </span>
                      <span className="shrink-0 font-mono text-[11.5px] text-muted-foreground tabular-nums">
                        {act.planned}′
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        )}

        {step === "actual" && (
          <div>
            <p className="text-[13px] leading-[1.75] text-muted-foreground">
              模型不能替你生成「已完成」。实际投入只来自你亲手记录的事件；下面模拟记一笔真实投入。
            </p>
            <div className="mt-4 flex flex-wrap items-center gap-2">
              {[0, 45, 90, 120].map((v) => (
                <button
                  key={v}
                  type="button"
                  aria-pressed={actual === v}
                  onClick={() => setActual(v)}
                  className={`rounded-lg border px-3 py-2 text-[12px] font-bold tabular-nums ${
                    actual === v
                      ? "border-primary bg-primary text-[#1a0d08]"
                      : "border-border bg-card text-muted-foreground hover:border-primary/40"
                  }`}
                >
                  {v === 0 ? "尚未记录" : `+${v} 分钟`}
                </button>
              ))}
            </div>
            <div className="mt-5 rounded-xl border border-brand-line bg-brand-soft/60 p-4">
              <span className="font-mono text-[10.5px] text-primary uppercase">本周时间</span>
              <p className="mt-2 text-[14px] font-semibold text-ink">
                {actual === 0
                  ? "本周还没有真实投入记录。"
                  : `完成个人作品原型与说明 · 实际投入 ${actual} 分钟 · 写下 3 条可回看的决策依据`}
              </p>
              <p className="mt-2 text-[11.5px] text-faint">
                来源：2026-12-22 每日记录 · 与计划分钟分开保存，不会被计划覆盖。
              </p>
            </div>
          </div>
        )}

        {step === "review" && (
          <div>
            <p className="text-[13px] leading-[1.75] text-muted-foreground">
              复盘汇总已确认证据、计划与实际投入的差距，并生成可编辑、可导出的复盘与报告。
            </p>
            <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
              {[
                ["已确认证据", `${confirmedCount} 条`],
                ["周容量", `${capacity}′`],
                ["计划预留", `${plannedTotal}′`],
                ["真实投入", `${actual}′`],
              ].map(([label, value]) => (
                <div key={label} className="rounded-xl border border-border bg-card p-3.5">
                  <span className="block text-[11px] text-faint">{label}</span>
                  <strong className="mt-1 block text-[20px] font-extrabold text-ink tabular-nums">{value}</strong>
                </div>
              ))}
            </div>
            <div className="mt-4 rounded-xl border border-border bg-card p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-mono text-[10.5px] text-primary uppercase">REVIEW EXPORT / 预览</span>
                <button
                  type="button"
                  onClick={() => setShowExport((v) => !v)}
                  className="text-[12px] font-bold text-primary hover:underline"
                >
                  {showExport ? "收起 Markdown" : "展开 Markdown"}
                </button>
              </div>
              {showExport && (
                <pre className="mt-3 overflow-x-auto rounded-lg border border-border bg-secondary p-3 font-mono text-[11.5px] leading-[1.7] text-ink-2">
                  {markdown}
                </pre>
              )}
              {!showExport && (
                <p className="mt-2 text-[12.5px] leading-[1.75] text-muted-foreground">
                  下一步：保留有效证据，撤回失效来源，把复盘里真正起作用的部分带进下一周。
                </p>
              )}
            </div>
          </div>
        )}
      </div>

      <div className="mt-4 flex items-center justify-between gap-3">
        <span className="font-mono text-[11px] text-faint">
          STEP {steps[activeIndex].no} / 05 · {steps[activeIndex].label}
        </span>
        <div className="flex gap-2">
          {activeIndex > 0 && (
            <button
              type="button"
              onClick={() => setStep(steps[activeIndex - 1].id)}
              className="rounded-xl border border-border bg-secondary px-3.5 py-2 text-[12px] font-bold text-muted-foreground hover:text-ink"
            >
              上一步
            </button>
          )}
          {activeIndex < steps.length - 1 ? (
            <button
              type="button"
              onClick={() => setStep(steps[activeIndex + 1].id)}
              className="inline-flex items-center gap-1.5 rounded-xl bg-primary px-4 py-2 text-[12px] font-bold text-[#1a0d08]"
            >
              下一步 <ArrowRight className="size-3.5" />
            </button>
          ) : (
            <span className="inline-flex items-center gap-1.5 rounded-xl border border-[#c9f27a]/40 bg-[#c9f27a]/12 px-3.5 py-2 text-[12px] font-bold text-[#c9f27a]">
              <Sparkles className="size-3.5" /> 已完成完整链路
            </span>
          )}
        </div>
      </div>
    </section>
  );
}
