import * as React from "react";

import { cn } from "@/lib/utils";

function Input({ className, type, ...props }: React.ComponentProps<"input">) {
  return (
    <input
      type={type}
      data-slot="input"
      className={cn(
        "flex h-10 w-full min-w-0 rounded-[10px] border border-[var(--line-strong)] bg-card px-3 py-2 text-sm text-ink shadow-xs transition-[border-color,box-shadow,background] outline-none",
        "placeholder:text-faint hover:border-[var(--hover-line)] focus-visible:border-primary focus-visible:ring-[3px] focus-visible:ring-primary/18",
        "disabled:cursor-not-allowed disabled:bg-surface-3 disabled:text-muted-foreground",
        "file:border-0 file:bg-transparent file:text-sm file:font-medium",
        className
      )}
      {...props}
    />
  );
}

export { Input };
