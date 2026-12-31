"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

/**
 * Older links and tray shortcuts pointed at /capture. Writing a record now
 * lives on the personal records page so there is a single place to write,
 * review and edit records.
 */
export default function CaptureRedirect() {
  const router = useRouter();
  useEffect(() => {
    router.replace("/records?new=1");
  }, [router]);
  return (
    <main className="site-page">
      <p role="status" className="px-6 py-16 text-center text-[13px] text-muted-foreground">
        正在打开记录页…
      </p>
    </main>
  );
}
