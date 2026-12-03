"use client";

import { SESSION_CHANGE } from "@/lib/api";
import { useEffect, useState } from "react";

export function usePersonalSessionRevision() {
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const reset = () => setRevision((value) => value + 1);
    window.addEventListener(SESSION_CHANGE, reset);
    return () => window.removeEventListener(SESSION_CHANGE, reset);
  }, []);
  return revision;
}
