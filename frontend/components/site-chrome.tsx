import Link from "next/link";
import { Code2 } from "lucide-react";

import { Logo } from "@/components/shell/logo";

type Page = "home" | "today" | "demo" | "architecture" | "start" | "workspace" | "agent" | "settings" | "records" | "week" | "profile" | "import" | "planning" | "review" | "interview" | "timeline";

/**
 * Navigation now lives in the global AppShell (sidebar + topbar).
 * `SiteHeader` is kept as a no-op so existing pages keep compiling while
 * they are migrated page by page.
 */
export function SiteHeader(props: { active: Page }) {
  void props;
  return null;
}

export function SiteFooter() {
  return (
    <footer className="mt-16 border-t border-white/[0.08] bg-[#0b0a08]/85">
      <div className="mx-auto grid max-w-[1200px] gap-10 px-6 py-14 md:grid-cols-[1.2fr_1fr_1fr] md:px-10">
        <div>
          <Logo className="text-ink" subtitle="Local-first growth OS" />
          <p className="mt-4 max-w-xs text-[13px] leading-relaxed text-muted-foreground">
            记录经历、认识自己、安排下一步，并根据真实投入持续复盘。开源、本地优先、可随时导出与删除。
          </p>
        </div>
        <div className="grid grid-cols-2 gap-8 md:contents">
          <div>
            <h4 className="font-mono text-[10px] font-semibold tracking-[0.16em] text-faint uppercase">产品</h4>
            <ul className="mt-4 grid gap-2.5 text-[13px] text-ink-2">
              <li><Link className="transition-colors hover:text-primary" href="/home">我的主页</Link></li>
              <li><Link className="transition-colors hover:text-primary" href="/agent">个人助手</Link></li>
              <li><Link className="transition-colors hover:text-primary" href="/records">个人记录</Link></li>
              <li><Link className="transition-colors hover:text-primary" href="/review">复盘与导出</Link></li>
            </ul>
          </div>
          <div>
            <h4 className="font-mono text-[10px] font-semibold tracking-[0.16em] text-faint uppercase">了解更多</h4>
            <ul className="mt-4 grid gap-2.5 text-[13px] text-ink-2">
              <li><Link className="transition-colors hover:text-primary" href="/demo">案例体验</Link></li>
              <li><Link className="transition-colors hover:text-primary" href="/architecture">系统设计</Link></li>
              <li><Link className="transition-colors hover:text-primary" href="/start">快速开始</Link></li>
              <li>
                <a className="inline-flex items-center gap-1.5 transition-colors hover:text-primary" href="https://github.com/wenmo-yu/LifeLens" target="_blank" rel="noreferrer">
                  <Code2 className="size-3.5" /> GitHub 仓库 ↗
                </a>
              </li>
            </ul>
          </div>
        </div>
      </div>
      <div className="border-t border-black/[0.05]">
        <div className="mx-auto flex max-w-[1200px] flex-wrap items-center justify-between gap-2 px-6 py-5 text-[11.5px] text-faint md:px-10">
          <span>© 2026 LifeLens · 开源项目（MIT）</span>
          <span>示例数据仅供体验 · 你的数据保存在本地</span>
        </div>
      </div>
    </footer>
  );
}
