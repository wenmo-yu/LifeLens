import * as React from "react";

import { cn } from "@/lib/utils";

function Textarea({ className, ...props }: React.ComponentProps<"textarea">) {
  return (
    <textarea
      data-slot="textarea"
      className={cn(
        "flex min-h-[88px] w-full rounded-[10px] border border-[var(--line-strong)] bg-card px-3 py-2.5 text-sm text-ink shadow-xs transition-[border-color,box-shadow,background] outline-none",
        "placeholder:text-faint hover:border-[var(--hover-line)] focus-visible:border-primary focus-visible:ring-[3px] focus-visible:ring-primary/18",
        "disabled:cursor-not-allowed disabled:bg-surface-3 disabled:text-muted-foreground",
        className
      )}
      {...props}
    />
  );
}

export { Textarea };
