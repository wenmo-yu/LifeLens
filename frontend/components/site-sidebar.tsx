"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const groups = [
  { label: "个人工作台", links: [
    { href: "/home", label: "我的主页" },
    { href: "/agent", label: "个人助手" },
    { href: "/week", label: "每周行动" },
    { href: "/planning", label: "目标与计划" },
    { href: "/review", label: "复盘与产物" },
    { href: "/inbox", label: "待审核" },
    { href: "/capture", label: "快速采集" },
  ] },
  { label: "我的资料", links: [
    { href: "/records", label: "个人记录" },
    { href: "/timeline", label: "人生时间线" },
    { href: "/profile", label: "个人档案" },
    { href: "/insights", label: "个人认知" },
    { href: "/interview", label: "个人访谈" },
    { href: "/import", label: "资料中心" },
    { href: "/workspace", label: "职业档案与账号" },
    { href: "/settings", label: "设置" },
  ] },
  { label: "帮助", links: [
    { href: "/start", label: "快速开始" },
    { href: "/demo", label: "案例体验" },
    { href: "/architecture", label: "系统设计" },
  ] },
];

export function SiteSidebar() {
  const pathname = usePathname() || "/";
  return <aside className="site-sidebar" aria-label="站点导航">
    <Link className="sidebar-brand" href="/" aria-label="LifeLens 首页">
      <span className="site-brand-mark">L<span>·</span></span>
      <span className="site-brand-word">LifeLens</span>
    </Link>
    <nav className="sidebar-nav">
      {groups.map((group) => <div className="sidebar-group" key={group.label}>
        <span className="sidebar-label">{group.label}</span>
        {group.links.map((link) => <Link key={link.href} href={link.href} className="sidebar-link"
          aria-current={pathname === link.href || pathname.startsWith(link.href + "/") ? "page" : undefined}>
          <span className="sidebar-dot" aria-hidden="true" />
          {link.label}
        </Link>)}
      </div>)}
    </nav>
  </aside>;
}
