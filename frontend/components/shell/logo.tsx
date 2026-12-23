import Link from "next/link";

import { cn } from "@/lib/utils";

export function LogoMark({ className }: { className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "relative grid size-9 shrink-0 place-items-center overflow-hidden rounded-[11px] bg-gradient-to-br from-[#ff835f] via-[#ff6a3d] to-[#a83c16] text-[15px] font-extrabold text-[#1a0d08] shadow-[0_4px_14px_-3px_rgba(255,106,61,.45),inset_0_1px_0_rgba(255,255,255,.3)]",
        className
      )}
    >
      <span className="relative z-10 leading-none">L</span>
      <span className="absolute -top-2 -right-2 size-4 rounded-full bg-[#1a0d08]/25 blur-[6px]" />
      <span className="absolute inset-x-[7px] bottom-[6px] h-[1.5px] rounded-full bg-white/40" />
    </span>
  );
}

export function Logo({
  href = "/",
  className,
  markClassName,
  wordClassName,
  subtitle = "Local-first growth OS",
}: {
  href?: string;
  className?: string;
  markClassName?: string;
  wordClassName?: string;
  subtitle?: string | null;
}) {
  return (
    <Link href={href} className={cn("group flex w-max items-center gap-2.5", className)} aria-label="LifeLens 首页">
      <LogoMark className={markClassName} />
      <span className={cn("grid leading-none", wordClassName)}>
        <span className="text-[16px] font-bold tracking-[-0.03em]">LifeLens</span>
        {subtitle ? (
          <span className="mt-1 font-mono text-[9px] font-medium tracking-[0.14em] text-current opacity-45 uppercase">
            {subtitle}
          </span>
        ) : null}
      </span>
    </Link>
  );
}
