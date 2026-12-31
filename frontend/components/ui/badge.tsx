import * as React from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";

import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex w-fit shrink-0 items-center justify-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold tracking-[0.01em] whitespace-nowrap transition-colors [&>svg]:pointer-events-none [&>svg]:size-3",
  {
    variants: {
      variant: {
        default: "border-transparent bg-primary text-primary-foreground",
        secondary: "border-border bg-secondary text-ink-2",
        outline: "border-border text-muted-foreground",
        accent: "border-[var(--brand-line)] bg-[var(--brand-soft)] text-[var(--brand-ink)]",
        success: "border-border-strong bg-[var(--success-soft)] text-[var(--success)]",
        warn: "border-border-strong bg-[var(--warn-soft)] text-[var(--warn)]",
        destructive: "border-border-strong bg-[var(--danger-soft)] text-[var(--danger)]",
        dark: "border-white/10 bg-white/8 text-cream/90 [--brand:#ff6a3d] [--brand-hover:#ff835f] backdrop-blur",
      },
    },
    defaultVariants: { variant: "secondary" },
  }
);

function Badge({
  className,
  variant,
  asChild = false,
  ...props
}: React.ComponentProps<"span"> & VariantProps<typeof badgeVariants> & { asChild?: boolean }) {
  const Comp = asChild ? Slot : "span";
  return (
    <Comp data-slot="badge" className={cn(badgeVariants({ variant }), className)} {...props} />
  );
}

export { Badge, badgeVariants };
