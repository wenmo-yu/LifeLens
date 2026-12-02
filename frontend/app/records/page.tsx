import type { Metadata } from "next";
import { Suspense } from "react";
import { RecordsWorkspace } from "./records-workspace";

export const metadata: Metadata = { title: "个人记录 · LifeLens" };

export default function RecordsPage() {
  return <Suspense fallback={<p role="status">正在读取个人记录…</p>}><RecordsWorkspace /></Suspense>;
}
