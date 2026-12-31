import type { ReactNode } from "react";
import type { LucideIcon } from "lucide-react";

import { cn } from "@/lib/utils";

const tones = {
  default: "border-border bg-secondary text-ink-2",
  brand: "border-[var(--brand-line)] bg-[var(--brand-soft)] text-[var(--brand-ink)]",
  lime: "border-border-strong bg-[var(--success-soft)] text-[var(--success)]",
} as const;

export function EmptyState({
  icon: Icon,
  title,
  description,
  steps,
  action,
  secondaryAction,
  tone = "brand",
  compact = false,
  className,
}: {
  icon: LucideIcon;
  title: string;
  description?: string;
  steps?: string[];
  action?: ReactNode;
  secondaryAction?: ReactNode;
  tone?: keyof typeof tones;
  compact?: boolean;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "grid justify-items-center gap-3 rounded-2xl border border-dashed border-border bg-card/50 px-5 text-center sm:px-6",
        compact ? "py-8" : "py-12",
        className
      )}
    >
      <span className={cn("grid size-12 place-items-center rounded-2xl border shadow-xs", tones[tone])}>
        <Icon className="size-5" strokeWidth={1.8} />
      </span>
      <div className="max-w-md">
        <p className="text-[15px] font-bold tracking-[-0.015em] text-ink">{title}</p>
        {description ? (
          <p className="mt-1.5 text-[13px] leading-relaxed text-muted-foreground">{description}</p>
        ) : null}
      </div>
      {steps?.length ? (
        <ol className="mt-1 grid w-full max-w-md gap-2 text-left">
          {steps.map((step, index) => (
            <li
              key={step}
              className="flex items-start gap-2.5 rounded-xl border border-border/70 bg-secondary/40 px-3 py-2 text-[12.5px] leading-relaxed text-ink-2"
            >
              <span className="mt-px grid size-5 shrink-0 place-items-center rounded-md bg-primary/15 font-mono text-[10px] font-bold text-primary">
                {index + 1}
              </span>
              <span>{step}</span>
            </li>
          ))}
        </ol>
      ) : null}
      {action || secondaryAction ? (
        <div className="mt-2 flex flex-wrap items-center justify-center gap-2">
          {action}
          {secondaryAction}
        </div>
      ) : null}
    </div>
  );
}
