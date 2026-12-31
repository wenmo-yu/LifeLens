import type { Metadata, Viewport } from "next";
import { AppShell } from "@/components/shell/app-shell";
import { THEME_INIT_SCRIPT, ThemeProvider } from "@/components/theme/theme-provider";
import "./globals.css";

// Fonts are resolved by the local CSS stacks in styles/tokens.css and
// styles/base.css. Removing next/font/google keeps offline and air-gapped
// builds deterministic; no webfont request is needed to render the product.
export const metadata: Metadata = {
  title: "LifeLens · 个人成长工作台",
  description: "记录经历和个人档案，按可用时间安排目标与行动，并根据实际投入复盘。",
};

export const viewport: Viewport = {
  themeColor: "#17130e",
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="zh-CN" data-theme="dark">
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      </head>
      <body>
        <ThemeProvider>
          <a
            href="#main-content"
            className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-[100] focus:rounded-lg focus:bg-primary focus:px-4 focus:py-2 focus:text-sm focus:text-primary-foreground"
          >
            跳到主要内容
          </a>
          <AppShell>{children}</AppShell>
        </ThemeProvider>
      </body>
    </html>
  );
}
