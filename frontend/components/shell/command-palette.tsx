"use client";

import { useRouter } from "next/navigation";
import {
  FolderInput,
  PlayCircle,
  Plus,
  Rocket,
  RotateCcw,
  Sparkles,
  Zap,
} from "lucide-react";

import {
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandShortcut,
} from "@/components/ui/command";
import { allNavLinks } from "@/components/shell/nav";

const quickActions = [
  { href: "/capture", label: "快速记录今天", icon: Zap, hint: "记录" },
  { href: "/agent", label: "问个人助手", icon: Sparkles, hint: "助手" },
  { href: "/import", label: "导入资料", icon: FolderInput, hint: "导入" },
  { href: "/review", label: "查看复盘与产物", icon: RotateCcw, hint: "复盘" },
  { href: "/demo", label: "打开虚构案例体验", icon: PlayCircle, hint: "案例" },
  { href: "/start", label: "快速开始指南", icon: Rocket, hint: "开始" },
];

export function CommandPalette({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const router = useRouter();

  function go(href: string) {
    onOpenChange(false);
    router.push(href);
  }

  return (
    <CommandDialog open={open} onOpenChange={onOpenChange}>
      <CommandInput placeholder="搜索页面、资料或快捷操作…" />
      <CommandList>
        <CommandEmpty>没有找到匹配的页面或操作。</CommandEmpty>
        <CommandGroup heading="快捷操作">
          {quickActions.map((action) => {
            const Icon = action.icon;
            return (
              <CommandItem
                key={action.href}
                value={`${action.label} ${action.hint} ${action.href}`}
                onSelect={() => go(action.href)}
              >
                <Icon className="size-4 text-primary/80" />
                <span>{action.label}</span>
                <CommandShortcut>{action.href}</CommandShortcut>
              </CommandItem>
            );
          })}
        </CommandGroup>
        <CommandGroup heading="全部页面">
          {allNavLinks.map((link) => {
            const Icon = link.icon;
            return (
              <CommandItem
                key={link.href}
                value={`${link.label} ${link.keywords ?? ""} ${link.href}`}
                onSelect={() => go(link.href)}
              >
                <Icon className="size-4" />
                <span>{link.label}</span>
                <CommandShortcut>{link.href}</CommandShortcut>
              </CommandItem>
            );
          })}
        </CommandGroup>
      </CommandList>
    </CommandDialog>
  );
}

export function CommandHint() {
  return (
    <span className="inline-flex items-center gap-1 text-faint">
      <Plus className="size-3" />
      快捷入口
    </span>
  );
}
