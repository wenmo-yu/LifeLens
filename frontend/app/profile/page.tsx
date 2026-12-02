import type { Metadata } from "next";
import { DesktopOnly } from "@/components/desktop-only";
import { SiteHeader } from "@/components/site-chrome";
import Link from "next/link";
import styles from "./s2.module.css";
import { ProfileWorkspace } from "./profile-workspace";

export const metadata: Metadata = { title: "个人档案 · LifeLens" };

export default function ProfilePage() {
  return <DesktopOnly fallback={<main className="site-page">
    <SiteHeader active="profile" />
    <div className={styles.workspace}>
      <h1>个人档案与说明书</h1>
      <p>请在 LifeLens Windows 客户端使用个人档案。</p>
      <Link href="/workspace">返回 Web 工作台</Link>
    </div>
  </main>}>
    <ProfileWorkspace />
  </DesktopOnly>;
}
