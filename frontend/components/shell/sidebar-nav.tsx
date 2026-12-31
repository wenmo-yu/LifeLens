"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { motion } from "motion/react";
import { PanelLeftClose, PanelLeftOpen, ShieldCheck } from "lucide-react";

import { cn } from "@/lib/utils";
import { Logo } from "@/components/shell/logo";
import { activeNavHref, navGroups } from "@/components/shell/nav";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";

export function SidebarNav({
  collapsed = false,
  mobile = false,
  onToggleCollapse,
  onNavigate,
}: {
  collapsed?: boolean;
  mobile?: boolean;
  onToggleCollapse?: () => void;
  onNavigate?: () => void;
}) {
  const pathname = usePathname() || "/";
  const active = activeNavHref(pathname);
  const showLabels = mobile || !collapsed;

  return (
    <div className="relative flex h-full w-full flex-col overflow-hidden bg-[var(--rail-bg)] text-[var(--rail-ink)]">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 bg-[radial-gradient(420px_260px_at_18%_0%,var(--rail-glow-1),transparent_70%),radial-gradient(340px_280px_at_100%_100%,var(--rail-glow-2),transparent_72%)]"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 opacity-[0.35] [background-image:linear-gradient(var(--rail-grid)_1px,transparent_1px),linear-gradient(90deg,var(--rail-grid)_1px,transparent_1px)] [background-size:44px_44px] [mask-image:radial-gradient(80%_60%_at_50%_0%,black,transparent)]"
      />

      <div
        className={cn(
          "relative z-10 flex h-16 shrink-0 items-center gap-2 border-b border-[var(--rail-line)] px-4",
          collapsed && "justify-center px-3"
        )}
      >
        <Logo
          href="/home"
          className="min-w-0"
          markClassName="size-9"
          wordClassName="text-[var(--rail-ink-2)]"
          subtitle={collapsed && !mobile ? null : "Local-first growth OS"}
        />
        {!mobile && onToggleCollapse ? (
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                onClick={onToggleCollapse}
                aria-label={collapsed ? "展开侧边栏" : "收起侧边栏"}
                className={cn(
                  "ml-auto grid size-8 shrink-0 place-items-center rounded-lg border border-[var(--rail-line)] bg-[var(--rail-soft)] p-0 text-[var(--rail-muted)] shadow-none transition-colors hover:translate-y-0 hover:border-[var(--rail-hover-strong)] hover:bg-[var(--rail-hover-strong)] hover:text-[var(--rail-ink)]",
                  collapsed && "absolute top-1/2 -right-2.5 ml-0 size-6 -translate-y-1/2 rounded-full border-[var(--rail-toggle-border)] bg-[var(--rail-toggle-bg)] p-0 shadow-md hover:translate-y-[-50%]"
                )}
              >
                {collapsed ? <PanelLeftOpen className="size-3.5" /> : <PanelLeftClose className="size-4" />}
              </button>
            </TooltipTrigger>
            <TooltipContent side="right">{collapsed ? "展开侧边栏" : "收起侧边栏"}</TooltipContent>
          </Tooltip>
        ) : null}
      </div>

      <nav
        aria-label="站点导航"
        className={cn("relative z-10 flex-1 overflow-y-auto px-3 py-4", collapsed && "px-2.5")}
      >
        {navGroups.map((group, groupIndex) => (
          <div key={group.label} className={cn("mb-5", groupIndex > 0 && "mt-5")}>
            {showLabels ? (
              <span className="mb-2 block px-2.5 font-mono text-[10px] font-semibold tracking-[0.16em] text-[var(--rail-faint)] uppercase">
                {group.label}
              </span>
            ) : groupIndex > 0 ? (
              <span className="mx-auto mb-3 block h-px w-6 bg-[var(--rail-line)]" />
            ) : null}
            <div className="flex flex-col gap-1">
              {group.links.map((link) => {
                const Icon = link.icon;
                const isActive = active === link.href;
                const item = (
                  <Link
                    key={link.href}
                    href={link.href}
                    onClick={onNavigate}
                    aria-current={isActive ? "page" : undefined}
                    className={cn(
                      "group relative flex items-center gap-3 rounded-xl px-2.5 py-2.5 text-[13.5px] font-medium transition-colors",
                      isActive ? "text-[var(--rail-active-ink)]" : "text-[var(--rail-muted)] hover:bg-[var(--rail-hover)] hover:text-[var(--rail-ink)]",
                      collapsed && "justify-center px-0 py-2.5"
                    )}
                  >
                    {isActive ? (
                      <motion.span
                        layoutId={mobile ? "rail-active-mobile" : "rail-active"}
                        className="absolute inset-0 rounded-xl bg-[var(--rail-active)] ring-1 ring-[var(--rail-active-ring)]"
                        transition={{ type: "spring", stiffness: 520, damping: 42 }}
                      />
                    ) : null}
                    {isActive ? (
                      <span
                        aria-hidden="true"
                        className="absolute top-1/2 left-0 h-4 w-[3px] -translate-y-1/2 rounded-r-full bg-[var(--brand)]"
                      />
                    ) : null}
                    <Icon
                      className={cn(
                        "relative z-10 size-[18px] shrink-0 transition-colors",
                        isActive ? "text-[var(--brand)]" : "text-[var(--rail-faint)] group-hover:text-[var(--rail-muted)]"
                      )}
                      strokeWidth={1.8}
                    />
                    {showLabels ? <span className="relative z-10 truncate">{link.label}</span> : null}
                  </Link>
                );
                if (collapsed && !mobile) {
                  return (
                    <Tooltip key={link.href}>
                      <TooltipTrigger asChild>{item}</TooltipTrigger>
                      <TooltipContent side="right">{link.label}</TooltipContent>
                    </Tooltip>
                  );
                }
                return item;
              })}
            </div>
          </div>
        ))}
      </nav>

      <div className={cn("relative z-10 mt-auto border-t border-[var(--rail-line)] p-3", collapsed && "px-2")}>
        {showLabels ? (
          <div className="rounded-2xl border border-[var(--rail-line)] bg-[var(--rail-soft)] p-3.5">
            <div className="flex items-center gap-2 text-[12.5px] font-semibold text-[var(--rail-ink)]">
              <ShieldCheck className="size-4 text-[var(--pine)]" strokeWidth={1.9} />
              本地优先 · 你掌控数据
            </div>
            <p className="mt-1.5 text-[11.5px] leading-relaxed text-[var(--rail-faint)]">
              记录与档案保存在你的设备，可随时导出或删除。
            </p>
          </div>
        ) : (
          <Tooltip>
            <TooltipTrigger asChild>
              <div className="mx-auto grid size-9 place-items-center rounded-xl border border-[var(--rail-line)] bg-[var(--rail-soft)] text-[var(--pine)]">
                <ShieldCheck className="size-4" />
              </div>
            </TooltipTrigger>
            <TooltipContent side="right">本地优先 · 你掌控数据</TooltipContent>
          </Tooltip>
        )}
        <div
          className={cn(
            "mt-3 flex items-center justify-between px-1.5 font-mono text-[10px] tracking-[0.08em] text-[var(--rail-faint)]",
            collapsed && "justify-center px-0"
          )}
        >
          {showLabels ? <span>v0.1.0 · MIT</span> : <span>v0.1</span>}
          {showLabels ? <span className="inline-flex items-center gap-1.5"><span className="size-1.5 rounded-full bg-[var(--rail-status)]" />本地运行</span> : null}
        </div>
      </div>
    </div>
  );
}
