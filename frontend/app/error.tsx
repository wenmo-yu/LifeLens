"use client";

import Link from "next/link";
import { AlertTriangle, RotateCcw, ArrowLeft } from "lucide-react";

export default function ErrorBoundary({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <main className="grid min-h-[calc(100dvh-var(--topbar))] place-items-center px-5 py-16">
      <div className="w-full max-w-[520px] rounded-[28px] border border-border bg-card p-8 text-center shadow-[var(--shadow-lg)] sm:p-10">
        <span className="mx-auto grid size-14 place-items-center rounded-2xl bg-[var(--danger-soft)] text-[var(--danger)]">
          <AlertTriangle className="size-6" />
        </span>
        <span className="mt-6 inline-flex items-center gap-2 font-mono text-[10.5px] font-semibold tracking-[0.18em] text-danger uppercase">
          SOMETHING BROKE
        </span>
        <h1 className="mt-3 text-[28px] font-extrabold tracking-[-0.035em] text-ink">这个页面没能加载</h1>
        <p className="mx-auto mt-3 max-w-[380px] text-[13.5px] leading-[1.75] text-muted-foreground">
          可能是后端接口暂时不可用，或这次请求被中断。你的数据不会被改动；重试通常会恢复。
        </p>
        <div className="mt-7 flex flex-wrap items-center justify-center gap-3">
          <button type="button" onClick={reset} className="h-10 px-4">
            <RotateCcw className="size-4" /> 重试
          </button>
          <Link
            href="/"
            className="inline-flex h-10 items-center gap-2 rounded-[10px] border border-border-strong bg-card px-4 text-[13.5px] font-semibold text-ink-2 shadow-[var(--shadow-xs)] transition-colors hover:bg-secondary hover:text-ink"
          >
            <ArrowLeft className="size-4" /> 回到首页
          </Link>
        </div>
        {error.digest ? (
          <code className="mt-6 inline-block rounded-lg border border-border bg-secondary px-2.5 py-1 font-mono text-[11px] text-faint">
            错误编号 {error.digest}
          </code>
        ) : null}
      </div>
    </main>
  );
}
