"use client";

import { getPersonalWorkspaceSession } from "@/lib/api";
import { useRouter } from "next/navigation";
import { useEffect } from "react";

export function OpenPersonalHome() {
  const router = useRouter();
  useEffect(() => {
    const controller = new AbortController();
    void getPersonalWorkspaceSession(controller.signal).then((session) => {
      if (!controller.signal.aborted && session.user_id) router.replace("/home");
    }).catch(() => {});
    return () => controller.abort();
  }, [router]);
  return null;
}
