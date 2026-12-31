"use client";

import { Moon, Sun } from "lucide-react";

import { cn } from "@/lib/utils";
import { useTheme } from "@/components/theme/theme-provider";

export function ThemeToggle({
  className,
  variant = "shell",
}: {
  className?: string;
  variant?: "shell" | "hero";
}) {
  const { resolved, toggle } = useTheme();
  const isDark = resolved === "dark";
  const label = isDark ? "切换浅色外观" : "切换深色外观";

  return (
    <button
      type="button"
      onClick={toggle}
      aria-label={label}
      title={label}
      className={cn(
        "grid size-9 place-items-center rounded-lg border p-0 shadow-xs transition-colors hover:translate-y-0",
        variant === "shell"
          ? "border-border bg-card text-ink-2 hover:bg-secondary hover:text-ink"
          : "border-[var(--hero-line)] bg-[var(--hero-soft)] text-[var(--hero-ink)] hover:bg-[var(--hero-soft-hover)]",
        className,
      )}
    >
      {isDark ? <Sun className="size-4" /> : <Moon className="size-4" />}
    </button>
  );
}
