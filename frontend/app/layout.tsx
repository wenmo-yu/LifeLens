import type { Metadata } from "next";
import { SiteSidebar } from "@/components/site-sidebar";
import "./globals.css";

// Fonts are resolved by the local CSS stacks in styles/tokens.css and
// styles/base.css. Removing next/font/google keeps offline and air-gapped
// builds deterministic; no webfont request is needed to render the product.
export const metadata: Metadata = {
  title: "LifeLens · 个人成长工作台",
  description: "记录经历和个人档案，按可用时间安排目标与行动，并根据实际投入复盘。",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="zh-CN">
      <body>
        <SiteSidebar />
        <div className="site-main">{children}</div>
      </body>
    </html>
  );
}
