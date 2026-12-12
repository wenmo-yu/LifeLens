import Link from "next/link";

type Page = "home" | "today" | "demo" | "architecture" | "start" | "workspace" | "agent" | "settings" | "records" | "week" | "profile" | "import" | "planning" | "review" | "interview" | "timeline";

const links: { href: string; label: string; page: Page }[] = [
  { href: "/", label: "首页", page: "home" },
  { href: "/demo", label: "案例体验", page: "demo" },
  { href: "/architecture", label: "系统设计", page: "architecture" },
  { href: "/start", label: "快速开始", page: "start" },
  { href: "/agent", label: "个人助手", page: "agent" },
  { href: "/settings", label: "设置", page: "settings" },
];

const crumbs: Record<Page, string> = {
  home: "首页",
  today: "我的主页",
  demo: "虚构案例",
  architecture: "系统设计",
  start: "快速开始",
  workspace: "工作台",
  agent: "个人助手",
  settings: "设置",
  records: "个人记录",
  week: "每周计划",
  profile: "个人档案",
  import: "资料导入",
  planning: "目标与计划",
  review: "复盘与产物",
  interview: "可恢复访谈",
  timeline: "人生时间线",
};
const productLinks = [
  { href: "/home", label: "我的主页", page: "today" },
  { href: "/records", label: "个人记录", page: "records" },
  { href: "/timeline", label: "人生时间线", page: "timeline" },
  { href: "/week", label: "每周计划", page: "week" },
  { href: "/import", label: "资料导入", page: "import" },
  { href: "/profile", label: "个人档案", page: "profile" },
  { href: "/planning", label: "目标与计划", page: "planning" },
  { href: "/review", label: "复盘与产物", page: "review" },
  { href: "/interview", label: "可恢复访谈", page: "interview" },
  { href: "/agent", label: "个人助手", page: "agent" },
  { href: "/workspace", label: "资料与结果", page: "workspace" },
  { href: "/settings", label: "设置", page: "settings" },
] as const;

export function SiteHeader({ active }: { active: Page }) {
  const inProduct = productLinks.some((link) => link.page === active);
  const navigation = inProduct ? productLinks : links;
  const entries = navigation.map((link) => (
    <Link key={link.href} href={link.href} aria-current={active === link.page ? "page" : undefined}>
      {link.label}
    </Link>
  ));
  return (
    <header className="site-header">
      <span className="site-crumb">LifeLens <b>/ {crumbs[active]}</b></span>
      <Link className="site-brand" href="/" aria-label="LifeLens 首页">
        <span className="site-brand-mark">L<span>·</span></span>
        <span className="site-brand-word">LifeLens</span>
      </Link>
      <nav className="site-nav" aria-label="主导航">
        {entries}
      </nav>
      <details className="site-mobile-menu">
        <summary>菜单</summary>
        <div>{entries}</div>
      </details>
      {!inProduct && <Link className="site-nav-action" href="/home">
        进入工作台 <span>↗</span>
      </Link>}
    </header>
  );
}

export function SiteFooter() {
  return (
    <footer className="site-footer">
      <div><strong>LifeLens<span>·</span></strong><p>个人记录、目标规划与周期复盘。</p></div>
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
