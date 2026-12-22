import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

/** Merge conditional class names and resolve Tailwind conflicts. */
export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

/** Format a number with grouping, e.g. 1280 -> "1,280". */
export function formatNumber(value: number) {
  return new Intl.NumberFormat("zh-CN").format(value);
}
