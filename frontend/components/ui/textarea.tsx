import * as React from "react";

import { cn } from "@/lib/utils";

function Textarea({ className, ...props }: React.ComponentProps<"textarea">) {
  return (
    <textarea
      data-slot="textarea"
      className={cn(
        "flex min-h-[88px] w-full rounded-[10px] border border-[#dad1c1] bg-card px-3 py-2.5 text-sm text-ink shadow-[0_1px_2px_rgba(25,20,12,.03)] transition-[border-color,box-shadow,background] outline-none",
        "placeholder:text-faint hover:border-[#c6bba7] focus-visible:border-primary focus-visible:ring-[3px] focus-visible:ring-primary/18",
        "disabled:cursor-not-allowed disabled:bg-secondary disabled:text-muted-foreground",
        className
      )}
      {...props}
    />
  );
}

export { Textarea };
