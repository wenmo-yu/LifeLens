import type { LucideIcon } from "lucide-react";
import {
  Brain,
  Briefcase,
  CalendarCheck,
  FolderInput,
  Home,
  Inbox,
  MessageSquare,
  Milestone,
  Network,
  Notebook,
  PlayCircle,
  Rocket,
  RotateCcw,
  Settings,
  Sparkles,
  Target,
  User,
} from "lucide-react";

export type NavLink = {
  href: string;
  label: string;
  icon: LucideIcon;
  keywords?: string;
};

export type NavGroup = {
  label: string;
  links: NavLink[];
};

export const navGroups: NavGroup[] = [
  {
    label: "个人工作台",
    links: [
      { href: "/home", label: "我的主页", icon: Home, keywords: "home dashboard today 首页" },
      { href: "/agent", label: "个人助手", icon: Sparkles, keywords: "agent ai chat 助手 对话" },
      { href: "/week", label: "每周计划", icon: CalendarCheck, keywords: "week plan 周计划 行动" },
      { href: "/planning", label: "目标与计划", icon: Target, keywords: "goal planning 目标" },
      { href: "/review", label: "复盘与导出", icon: RotateCcw, keywords: "review report 复盘 导出" },
      { href: "/inbox", label: "待确认", icon: Inbox, keywords: "inbox review 审核 待确认" },
    ],
  },
  {
    label: "我的资料",
    links: [
      { href: "/records", label: "个人记录", icon: Notebook, keywords: "records notes 记录" },
      { href: "/timeline", label: "人生时间线", icon: Milestone, keywords: "timeline 时间线" },
      { href: "/profile", label: "个人档案", icon: User, keywords: "profile 档案" },
      { href: "/insights", label: "个人认知", icon: Brain, keywords: "insights 认知" },
      { href: "/interview", label: "个人访谈", icon: MessageSquare, keywords: "interview 访谈" },
      { href: "/import", label: "资料导入", icon: FolderInput, keywords: "import 导入 资料 资料中心" },
      { href: "/workspace", label: "职业档案与账号", icon: Briefcase, keywords: "workspace career 职业 账号" },
      { href: "/settings", label: "设置", icon: Settings, keywords: "settings 设置" },
    ],
  },
  {
    label: "了解 LifeLens",
    links: [
      { href: "/start", label: "快速开始", icon: Rocket, keywords: "start 开始" },
      { href: "/demo", label: "案例体验", icon: PlayCircle, keywords: "demo 案例" },
      { href: "/architecture", label: "系统设计", icon: Network, keywords: "architecture 架构" },
    ],
  },
];

export const allNavLinks = navGroups.flatMap((group) => group.links);

const extraCrumbs: Record<string, string> = {
  "/insights/analysis": "深度分析",
  "/import/wechat": "微信聊天记录",
};

export function activeNavHref(pathname: string) {
  const normalized = pathname.replace(/\/+$/, "") || "/";
  const match = [...allNavLinks]
    .sort((a, b) => b.href.length - a.href.length)
    .find((link) => normalized === link.href || normalized.startsWith(link.href + "/"));
  return match?.href;
}

export function crumbFor(pathname: string) {
  const normalized = pathname.replace(/\/+$/, "") || "/";
  if (normalized === "/") return { group: "首页", label: "LifeLens" };
  const active = activeNavHref(normalized);
  for (const group of navGroups) {
    const link = group.links.find((item) => item.href === active);
    if (link) {
      return {
        group: group.label,
        label: extraCrumbs[normalized] ?? link.label,
      };
    }
  }
  return { group: "LifeLens", label: extraCrumbs[normalized] ?? "工作台" };
}
