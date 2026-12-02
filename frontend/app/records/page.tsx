import type { Metadata } from "next";
import { DesktopOnly } from "@/components/desktop-only";
import { SiteHeader } from "@/components/site-chrome";
import Link from "next/link";
import { RecordsWorkspace } from "./records-workspace";
import styles from "./records.module.css";

export const metadata: Metadata = { title: "个人记录 · LifeLens" };

export default function RecordsPage() {
  return <DesktopOnly fallback={<main className="site-page">
    <SiteHeader active="records" />
    <div className={styles.workspace}>
      <h1>个人记录</h1>
      <p>请在 LifeLens Windows 客户端使用个人记录。</p>
      <Link href="/workspace">返回 Web 工作台</Link>
    </div>
  </main>}>
    <RecordsWorkspace />
  </DesktopOnly>;
}
