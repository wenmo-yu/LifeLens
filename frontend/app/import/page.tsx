import type { Metadata } from "next";
import { DesktopOnly } from "@/components/desktop-only";
import { SiteHeader } from "@/components/site-chrome";
import Link from "next/link";
import styles from "../profile/s2.module.css";
import { ImportWorkspace } from "./import-workspace";

export const metadata: Metadata = { title: "资料导入 · LifeLens" };

export default function ImportPage() {
  return <DesktopOnly fallback={<main className="site-page">
    <SiteHeader active="import" />
    <div className={styles.workspace}>
      <h1>资料导入</h1>
      <p>请在 LifeLens Windows 客户端导入本地资料。</p>
      <Link href="/workspace">返回 Web 工作台</Link>
    </div>
  </main>}>
    <ImportWorkspace />
  </DesktopOnly>;
}
