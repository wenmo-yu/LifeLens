"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  ChevronRight,
  Code2,
  Menu,
  Plus,
  Search,
  Settings,
  UserRound,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { crumbFor } from "@/components/shell/nav";
import { LogoMark } from "@/components/shell/logo";
import { ThemeToggle } from "@/components/theme/theme-toggle";

export function Topbar({
  onOpenCommand,
  onOpenMobileNav,
}: {
  onOpenCommand: () => void;
  onOpenMobileNav: () => void;
}) {
  const pathname = usePathname() || "/";
  const crumb = crumbFor(pathname);

  return (
    <header className="sticky top-0 z-30 flex h-16 items-center gap-3 border-b border-[var(--rail-line)] bg-[var(--topbar-bg)] px-4 backdrop-blur-xl saturate-150 md:px-7">
      <button
        type="button"
        onClick={onOpenMobileNav}
        aria-label="打开导航菜单"
        className="grid size-9 place-items-center rounded-lg border border-border bg-card p-0 text-ink-2 shadow-xs transition-colors hover:translate-y-0 hover:bg-secondary lg:hidden"
      >
        <Menu className="size-4.5" />
      </button>

      <Link href="/home" className="flex items-center gap-2 lg:hidden" aria-label="LifeLens 首页">
        <LogoMark className="size-8 rounded-[9px] text-[13px]" />
        <span className="hidden text-[15px] font-bold tracking-[-0.03em] text-ink sm:inline">LifeLens</span>
      </Link>

      <nav aria-label="面包屑" className="hidden min-w-0 items-center gap-1.5 text-[13px] lg:flex">
        <span className="font-mono text-[11px] font-medium tracking-[0.1em] text-faint uppercase">{crumb.group}</span>
        <ChevronRight className="size-3.5 text-faint/70" />
        <span className="truncate font-semibold text-ink">{crumb.label}</span>
      </nav>

      <div className="ml-auto flex items-center gap-2 sm:gap-2.5">
        <button
          type="button"
          onClick={onOpenCommand}
          className="group hidden h-9 w-[220px] items-center gap-2 rounded-[10px] border border-border bg-card/80 px-3 text-[13px] text-muted-foreground shadow-xs transition-all hover:translate-y-0 hover:border-[var(--hover-line)] hover:bg-card md:flex xl:w-[260px]"
          aria-label="打开命令面板"
        >
          <Search className="size-4 text-faint transition-colors group-hover:text-ink-2" />
          <span className="truncate">搜索页面、操作…</span>
          <kbd className="ml-auto">⌘K</kbd>
        </button>
        <button
          type="button"
          onClick={onOpenCommand}
          className="grid size-9 place-items-center rounded-lg border border-border bg-card p-0 text-ink-2 shadow-xs transition-colors hover:translate-y-0 hover:bg-secondary md:hidden"
          aria-label="搜索"
        >
          <Search className="size-4" />
        </button>

        <Button
          asChild
          size="sm"
          variant={pathname === "/home" ? "secondary" : "default"}
          className="h-9 rounded-[10px] px-3.5"
        >
          <Link href="/records?new=1" aria-label="写一条记录">
            <Plus className="size-4" strokeWidth={2.2} />
            <span className="hidden sm:inline">写记录</span>
          </Link>
        </Button>

        <ThemeToggle />

        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              aria-label="账户菜单"
              className="grid size-9 place-items-center rounded-full border-0 bg-gradient-to-br from-[var(--brand-hover)] to-[var(--brand)] p-0 text-[13px] font-bold text-[var(--on-brand)] shadow-sm ring-2 ring-[var(--rail-line)] transition-transform hover:translate-y-0 hover:scale-[1.04] hover:shadow-sm"
            >
              我
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-56">
            <DropdownMenuLabel>我的空间</DropdownMenuLabel>
            <DropdownMenuItem asChild>
              <Link href="/workspace">
                <UserRound />
                职业档案与账号
              </Link>
            </DropdownMenuItem>
            <DropdownMenuItem asChild>
              <Link href="/settings#appearance">
                <Settings />
                外观与设置
              </Link>
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem asChild>
              <a href="https://github.com/wenmo-yu/LifeLens" target="_blank" rel="noreferrer">
                <Code2 />
                开源仓库
                <span className="ml-auto text-[11px] text-faint">↗</span>
              </a>
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </header>
  );
}
