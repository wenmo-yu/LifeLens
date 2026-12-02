import Link from "next/link";
import { DesktopOnly } from "@/components/desktop-only";

type Page = "home" | "demo" | "architecture" | "start" | "workspace" | "agent" | "settings" | "records" | "week" | "profile" | "import" | "planning" | "review";

const links: { href: string; label: string; page: Page }[] = [
  { href: "/", label: "首页", page: "home" },
  { href: "/demo", label: "案例体验", page: "demo" },
  { href: "/architecture", label: "系统设计", page: "architecture" },
  { href: "/start", label: "快速开始", page: "start" },
  { href: "/agent", label: "职业 Agent", page: "agent" },
  { href: "/settings", label: "设置", page: "settings" },
];

const crumbs: Record<Page, string> = {
  home: "首页",
  demo: "虚构案例",
  architecture: "系统设计",
  start: "快速开始",
  workspace: "工作台",
  agent: "职业 Agent",
  settings: "设置",
  records: "个人记录",
  week: "每周计划",
  profile: "个人档案",
  import: "资料导入",
  planning: "目标与计划",
  review: "复盘与产物",
};
const productLinks = [
  { href: "/records", label: "个人记录", page: "records", desktopOnly: true },
  { href: "/week", label: "每周计划", page: "week", desktopOnly: true },
  { href: "/import", label: "资料导入", page: "import", desktopOnly: true },
  { href: "/profile", label: "个人档案", page: "profile", desktopOnly: true },
  { href: "/planning", label: "目标与计划", page: "planning", desktopOnly: true },
  { href: "/review", label: "复盘与产物", page: "review", desktopOnly: true },
  { href: "/agent", label: "职业 Agent", page: "agent" },
  { href: "/workspace", label: "资料与结果", page: "workspace" },
  { href: "/settings", label: "设置", page: "settings" },
] as const;

export function SiteHeader({ active }: { active: Page }) {
  const inProduct = productLinks.some((link) => link.page === active);
  const navigation = inProduct ? productLinks : links;
  const entries = navigation.map((link) => {
    const entry = <Link key={link.href} href={link.href} aria-current={active === link.page ? "page" : undefined}>
      {link.label}
    </Link>;
    return "desktopOnly" in link ? <DesktopOnly key={link.href}>{entry}</DesktopOnly> : entry;
  });
  return (
    <header className="site-header">
      <span className="site-crumb">LifeLens <b>/ {crumbs[active]}</b></span>
      <Link className="site-brand" href="/" aria-label="LifeLens 首页">
        <span className="site-brand-mark">L<span>·</span></span>
        <span className="site-brand-word">LifeLens<small>EVIDENCE → DECISION</small></span>
      </Link>
      <nav className="site-nav" aria-label="主导航">
        {entries}
      </nav>
      <details className="site-mobile-menu">
        <summary>菜单</summary>
        <div>{entries}</div>
      </details>
      {!inProduct && <Link className="site-nav-action" href="/workspace">
        进入工作台 <span>↗</span>
      </Link>}
    </header>
  );
}

export function SiteFooter() {
  return (
    <footer className="site-footer">
      <div><strong>LifeLens<span>·</span></strong><p>把经历转为证据，把证据转为更清晰的职业判断。</p></div>
      <div className="site-footer-links">
        <Link href="/demo">案例体验</Link>
        <Link href="/architecture">系统设计</Link>
        <Link href="/start">快速开始</Link>
        <a href="https://github.com/wenmo-yu/careerlens" target="_blank" rel="noreferrer">CareerLens 源项目 ↗</a>
      </div>
      <span className="site-footer-bottom">© 2026 LifeLens · 开源项目 · 示例内容均为虚构</span>
    </footer>
  );
}
