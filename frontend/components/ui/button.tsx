import * as React from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";

import { cn } from "@/lib/utils";

const buttonVariants = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-[10px] text-[13.5px] font-semibold leading-none transition-all duration-200 outline-none select-none focus-visible:ring-[3px] focus-visible:ring-primary/25 focus-visible:border-primary disabled:pointer-events-none disabled:opacity-50 active:translate-y-0 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
  {
    variants: {
      variant: {
        default:
          "border border-[#a83c16] bg-gradient-to-b from-[#cc5328] to-[#b9451d] text-primary-foreground shadow-[0_1px_2px_rgba(90,32,10,.18),0_6px_14px_-6px_rgba(192,73,31,.55),inset_0_1px_0_rgba(255,255,255,.18)] hover:-translate-y-px hover:from-[#bb4720] hover:to-[#a23a15]",
        secondary:
          "border border-border bg-card text-ink shadow-xs hover:-translate-y-px hover:border-[#c9bda8] hover:bg-secondary",
        outline:
          "border border-border bg-transparent text-ink hover:border-[#c9bda8] hover:bg-secondary",
        ghost: "text-ink-2 hover:bg-secondary hover:text-ink",
        link: "text-primary underline-offset-4 hover:underline",
        destructive:
          "border border-[#8a211a] bg-gradient-to-b from-[#b2342a] to-[#96261e] text-white shadow-sm hover:from-[#9f2c23] hover:to-[#7d211a]",
        dark: "border border-white/10 bg-ink text-cream shadow-[0_8px_20px_-10px_rgba(0,0,0,.6)] hover:-translate-y-px hover:bg-ink-700",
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
