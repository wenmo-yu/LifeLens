import type { ReactNode } from "react";

import { cn } from "@/lib/utils";
import { Skeleton } from "@/components/ui/skeleton";

export function PageContainer({
  children,
  className,
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("mx-auto w-full max-w-[1240px] px-5 pt-7 pb-20 sm:px-7 md:px-9 md:pt-9", className)}>
      {children}
    </div>
  );
}

export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
  className,
}: {
  eyebrow?: ReactNode;
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  className?: string;
}) {
  return (
    <header className={cn("flex flex-wrap items-end justify-between gap-5", className)}>
      <div className="min-w-0">
        {eyebrow ? (
          <div className="flex items-center gap-2 font-mono text-[10.5px] font-semibold tracking-[0.16em] text-primary uppercase">
            <span className="h-px w-5 bg-primary/50" />
            {eyebrow}
          </div>
        ) : null}
        <h1 className="mt-2.5 text-[28px] leading-tight font-extrabold tracking-[-0.035em] text-ink sm:text-[34px]">
          {title}
        </h1>
        {description ? (
          <p className="mt-2.5 max-w-[680px] text-[13.5px] leading-[1.75] text-muted-foreground sm:text-[14px]">
            {description}
          </p>
        ) : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </header>
  );
}

export function InlineAlert({
  children,
  tone = "error",
  role = "alert",
  className,
}: {
  children: ReactNode;
  tone?: "error" | "warn" | "success" | "info";
  role?: "alert" | "status";
  className?: string;
}) {
  const tones = {
    error: "border-[var(--danger-line)] bg-[var(--danger-soft)] text-[var(--danger)]",
    warn: "border-[var(--warn-line)] bg-[var(--warn-soft)] text-[var(--warn)]",
    success: "border-[var(--success-line)] bg-[var(--success-soft)] text-[var(--success)]",
    info: "border-[var(--info-line)] bg-[var(--info-soft)] text-[var(--info)]",
  } as const;
  return (
    <p
      role={role}
      className={cn("flex flex-wrap items-center gap-2 rounded-xl border px-3.5 py-2.5 text-[13px] leading-relaxed", tones[tone], className)}
    >
      {children}
    </p>
  );
}

export function LoadingBlock({ rows = 3, label = "正在读取…" }: { rows?: number; label?: string }) {
  return (
    <div role="status" className="grid gap-3">
      <span className="sr-only">{label}</span>
      {Array.from({ length: rows }).map((_, index) => (
        <Skeleton key={index} className={cn("h-10 w-full", index === rows - 1 && rows > 1 && "w-2/3")} />
      ))}
    </div>
  );
}
