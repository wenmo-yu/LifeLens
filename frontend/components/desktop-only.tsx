"use client";

import { useSyncExternalStore, type ReactNode } from "react";
import { desktopAvailable } from "@/lib/desktop";

const subscribe = () => () => undefined;
const serverSnapshot = () => false;

export function DesktopOnly({ children, fallback = null }: {
  children: ReactNode;
  fallback?: ReactNode;
}) {
  const inDesktop = useSyncExternalStore(subscribe, desktopAvailable, serverSnapshot);
  return inDesktop ? children : fallback;
}
