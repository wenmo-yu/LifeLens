import * as React from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";

import { cn } from "@/lib/utils";

const buttonVariants = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-[10px] text-[13.5px] font-semibold leading-none transition-colors duration-200 outline-none select-none focus-visible:ring-[3px] focus-visible:ring-primary/25 focus-visible:border-primary disabled:pointer-events-none disabled:border-line disabled:bg-surface-3 disabled:text-muted-foreground disabled:opacity-100 disabled:shadow-none [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
  {
    variants: {
      variant: {
        default:
          "border border-transparent bg-brand text-primary-foreground shadow-xs hover:bg-brand-hover hover:shadow-sm",
        secondary:
          "border border-border-strong bg-card text-ink-2 shadow-xs hover:border-[var(--hover-line)] hover:bg-secondary hover:text-ink",
        outline:
          "border border-border bg-transparent text-ink hover:border-[var(--hover-line)] hover:bg-secondary",
        ghost: "text-ink-2 hover:bg-secondary hover:text-ink",
        link: "text-primary underline-offset-4 hover:underline",
        destructive:
          "border border-[var(--danger-solid-border)] bg-[var(--danger-solid)] text-[#fffdf8] shadow-xs hover:bg-[var(--danger-solid-hover)]",
        dark: "border border-white/10 bg-ink-800 text-cream [--brand:#ff6a3d] [--brand-hover:#ff835f] [--on-brand:#1a0d08] shadow-[0_8px_20px_-10px_rgba(0,0,0,.6)] hover:bg-ink-700",
      },
      size: {
        default: "h-10 px-4",
        sm: "h-8 rounded-lg px-3 text-xs",
        lg: "h-12 rounded-xl px-6 text-[15px]",
        icon: "size-9 rounded-lg p-0",
        "icon-sm": "size-8 rounded-lg p-0",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  }
);

function Button({
  className,
  variant,
  size,
  asChild = false,
  ...props
}: React.ComponentProps<"button"> &
  VariantProps<typeof buttonVariants> & {
    asChild?: boolean;
  }) {
  const Comp = asChild ? Slot : "button";
  return (
    <Comp
      data-slot="button"
      className={cn(buttonVariants({ variant, size, className }))}
      {...props}
    />
  );
}

export { Button, buttonVariants };
