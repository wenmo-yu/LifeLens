"use client";

import { useCallback, useEffect, useState, useSyncExternalStore, type CSSProperties } from "react";
import { usePathname } from "next/navigation";
import { motion, useReducedMotion } from "motion/react";

import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet";
import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { CommandPalette } from "@/components/shell/command-palette";
import { SidebarNav } from "@/components/shell/sidebar-nav";
import { Topbar } from "@/components/shell/topbar";

const STORAGE_KEY = "lifelens:rail-collapsed";
const RAIL_EVENT = "lifelens:rail-change";

function subscribeRail(callback: () => void) {
  window.addEventListener("storage", callback);
  window.addEventListener(RAIL_EVENT, callback);
  return () => {
    window.removeEventListener("storage", callback);
    window.removeEventListener(RAIL_EVENT, callback);
  };
}

function readCollapsed() {
  try {
    return window.localStorage.getItem(STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() || "/";
  const isLanding = pathname === "/";
  const collapsed = useSyncExternalStore(subscribeRail, readCollapsed, () => false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [commandOpen, setCommandOpen] = useState(false);
  const reduceMotion = useReducedMotion();

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setCommandOpen((value) => !value);
      }
    }
    if (isLanding) return;
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isLanding]);

  const toggleCollapsed = useCallback(() => {
    const next = !readCollapsed();
    try {
      window.localStorage.setItem(STORAGE_KEY, next ? "1" : "0");
    } catch {
      /* storage unavailable: keep expanded */
    }
    window.dispatchEvent(new Event(RAIL_EVENT));
  }, []);

  if (isLanding) {
    return (
      <TooltipProvider>
        {children}
        <Toaster />
      </TooltipProvider>
    );
  }

  return (
    <TooltipProvider>
      <div className="min-h-dvh" style={{ "--rail-w": collapsed ? "78px" : "264px" } as CSSProperties}>
        <aside
          className="fixed inset-y-0 left-0 z-40 hidden w-[var(--rail-w)] border-r border-[var(--rail-line)] shadow-[6px_0_28px_-18px_rgba(25,20,12,.45)] transition-[width] duration-300 ease-out lg:block"
          aria-label="侧边栏"
        >
          <SidebarNav collapsed={collapsed} onToggleCollapse={toggleCollapsed} />
        </aside>

        <Sheet open={mobileOpen} onOpenChange={setMobileOpen}>
          <SheetContent side="left" className="w-[86%] max-w-[300px] border-0 bg-[var(--rail-bg)] p-0 [&>button]:text-[var(--rail-muted)] [&>button:hover]:bg-[var(--rail-hover)] [&>button:hover]:text-[var(--rail-ink)]">
            <SheetTitle className="sr-only">站点导航</SheetTitle>
            <SheetDescription className="sr-only">在 LifeLens 各功能页面间切换</SheetDescription>
            <SidebarNav mobile onNavigate={() => setMobileOpen(false)} />
          </SheetContent>
        </Sheet>

        <div className="flex min-h-dvh min-w-0 flex-col transition-[padding-left] duration-300 ease-out lg:pl-[var(--rail-w)]">
          <Topbar onOpenCommand={() => setCommandOpen(true)} onOpenMobileNav={() => setMobileOpen(true)} />
          <motion.main
            key={pathname}
            id="main-content"
            initial={reduceMotion ? false : { opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.34, ease: [0.16, 1, 0.3, 1] }}
            className="min-w-0 flex-1 overflow-x-clip"
          >
            {children}
          </motion.main>
        </div>

        <CommandPalette open={commandOpen} onOpenChange={setCommandOpen} />
        <Toaster />
      </div>
    </TooltipProvider>
  );
}
