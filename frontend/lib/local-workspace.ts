"use client";

import { useSyncExternalStore } from "react";

const storageKey = "careerlens-local-workspace";
const initialUser = "demo-user";
const listeners = new Set<() => void>();
let currentUser = initialUser;

function current() {
  try {
    return window.sessionStorage.getItem(storageKey) ?? currentUser;
  } catch {
    return currentUser;
  }
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export function setLocalWorkspaceUser(value: string) {
  currentUser = value;
  try {
    window.sessionStorage.setItem(storageKey, value);
  } catch {
    // Keep the selection for the current page when session storage is disabled.
  }
  listeners.forEach((listener) => listener());
}

export function useLocalWorkspaceUser() {
  return useSyncExternalStore(subscribe, current, () => initialUser);
}
