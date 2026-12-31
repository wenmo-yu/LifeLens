import Link from "next/link";
import { ArrowLeft, Compass, LayoutGrid } from "lucide-react";

export default function NotFound() {
  return (
    <main className="grid min-h-[calc(100dvh-var(--topbar))] place-items-center px-5 py-16">
      <div className="w-full max-w-[520px] rounded-[28px] border border-border bg-card p-8 text-center shadow-[var(--shadow-lg)] sm:p-10">
        <span className="mx-auto grid size-14 place-items-center rounded-2xl bg-brand-soft text-primary">
          <Compass className="size-6" />
        </span>
        <span className="mt-6 inline-flex items-center gap-2 font-mono text-[10.5px] font-semibold tracking-[0.18em] text-primary uppercase">
          404 / NOT FOUND
        </span>
        <h1 className="mt-3 text-[28px] font-extrabold tracking-[-0.035em] text-ink">没有这个页面</h1>
        <p className="mx-auto mt-3 max-w-[380px] text-[13.5px] leading-[1.75] text-muted-foreground">
          链接可能已经改变，或者这个地址从未存在。工作台与案例体验都还在。
        </p>
        <div className="mt-7 flex flex-wrap items-center justify-center gap-3">
          <Link
            href="/workspace"
            className="inline-flex h-10 items-center gap-2 rounded-[10px] bg-primary px-4 text-[13.5px] font-semibold text-primary-foreground shadow-[var(--shadow-xs)] transition-colors hover:bg-[var(--brand-hover)]"
          >
            <LayoutGrid className="size-4" /> 进入工作台
          </Link>
          <Link
            href="/"
            className="inline-flex h-10 items-center gap-2 rounded-[10px] border border-border-strong bg-card px-4 text-[13.5px] font-semibold text-ink-2 shadow-[var(--shadow-xs)] transition-colors hover:bg-secondary hover:text-ink"
          >
            <ArrowLeft className="size-4" /> 回到首页
          </Link>
        </div>
      </div>
    </main>
  );
}
