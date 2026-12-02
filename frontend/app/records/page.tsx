import type { Metadata } from "next";
import { RecordsWorkspace } from "./records-workspace";

export const metadata: Metadata = { title: "个人记录 · LifeLens" };

export default function RecordsPage() {
  return <RecordsWorkspace />;
}
