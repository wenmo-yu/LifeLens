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
        accent: "border-[#ff6a3d]/35 bg-[#ff6a3d]/12 text-[#ff835f]",
        success: "border-[#c9f27a]/30 bg-[#c9f27a]/12 text-[#c9f27a]",
        warn: "border-[#f0b25c]/35 bg-[#f0b25c]/12 text-[#f0b25c]",
        destructive: "border-[#ff6b5e]/35 bg-[#ff6b5e]/12 text-[#ff6b5e]",
        dark: "border-white/10 bg-white/8 text-cream/90 backdrop-blur",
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
