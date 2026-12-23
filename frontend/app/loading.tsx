import { Loader2 } from "lucide-react";

import { Skeleton } from "@/components/ui/skeleton";

export default function Loading() {
  return (
    <main className="grid min-h-[calc(100dvh-var(--topbar))] place-items-center px-5 py-16" aria-busy="true" aria-live="polite">
      <div className="w-full max-w-[460px] rounded-[28px] border border-border bg-card p-8 shadow-[var(--shadow-sm)] sm:p-10">
        <span className="inline-flex items-center gap-2 font-mono text-[10.5px] font-semibold tracking-[0.18em] text-primary uppercase">
          <Loader2 className="size-3.5 animate-spin" /> LOADING
        </span>
        <h1 className="mt-3 text-[24px] font-extrabold tracking-[-0.03em] text-ink">正在加载</h1>
        <p className="mt-2 text-[13px] leading-[1.7] text-muted-foreground">正在准备工作台与最新数据，请稍候。</p>
        <div className="mt-6 grid gap-3" aria-hidden="true">
          <Skeleton className="h-9 w-full" />
          <Skeleton className="h-9 w-4/5" />
          <Skeleton className="h-9 w-3/5" />
        </div>
      </div>
    </main>
  );
}
