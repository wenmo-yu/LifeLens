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
        accent: "border-[#edc5b1] bg-[#fbeae1] text-[#a53c16]",
        success: "border-[#b9dccf] bg-[#e2f2ec] text-[#1c6653]",
        warn: "border-[#ecd7a6] bg-[#fbf0d7] text-[#8f5b12]",
        destructive: "border-[#efc0b8] bg-[#fbe7e3] text-[#a12b22]",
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
