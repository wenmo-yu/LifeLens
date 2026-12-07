"use client";

import Link from "next/link";
import { SiteHeader } from "@/components/site-chrome";
import {
  listArtifacts, listGoals, listPlans, listReviews, readPersonalSpec,
} from "@/lib/api";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import { useEffect, useState } from "react";
import styles from "../records/records.module.css";

type Summary = {
  claims: number | null; goals: number | null; plans: number | null;
  reviews: number | null; artifacts: number | null;
};

const cards = [
  { key: "claims", title: "继续记录与核对", href: "/profile", empty: "还没有确认的陈述" },
  { key: "goals", title: "整理当前目标", href: "/planning", empty: "还没有目标" },
  { key: "plans", title: "继续本周计划", href: "/planning", empty: "还没有计划草稿" },
  { key: "reviews", title: "完成一次复盘", href: "/review", empty: "还没有复盘" },
  { key: "artifacts", title: "阅读或导出产物", href: "/review", empty: "还没有产物" },
] as const;

export default function PersonalHome() {
  const revision = usePersonalSessionRevision();
  const [summary, setSummary] = useState<Summary>({
    claims: null, goals: null, plans: null, reviews: null, artifacts: null,
  });
  useEffect(() => {
    const controller = new AbortController();
    void Promise.allSettled([
      readPersonalSpec(), listGoals(controller.signal), listPlans(undefined, controller.signal),
      listReviews(), listArtifacts(),
    ]).then(([claims, goals, plans, reviews, artifacts]) => {
      if (controller.signal.aborted) return;
      const count = (result: PromiseSettledResult<{ length?: number; confirmed?: unknown[] }>) =>
        result.status === "fulfilled"
          ? (result.value.confirmed?.length ?? result.value.length ?? 0) : 0;
      setSummary({
        claims: claims.status === "fulfilled" ? claims.value.confirmed.length : null,
        goals: count(goals), plans: count(plans), reviews: count(reviews), artifacts: count(artifacts),
      });
    });
    return () => controller.abort();
  }, [revision]);
  return <main className="site-page">
    <SiteHeader active="workspace" />
    <div className={styles.workspace}>
      <header className={styles.heading}>
        <h1>我的主页</h1>
        <span className={styles.muted}>从已有记录继续，而不是从空白页面开始</span>
      </header>
      <div className={styles.grid}>
        {cards.map((card) => {
          const value = summary[card.key];
          return <section className={styles.card} key={card.key}>
            <h2>{card.title}</h2>
            <p className={styles.muted}>{value === null ? "无法读取，请检查登录状态"
              : value === 0 ? card.empty : `已有 ${value} 项可继续处理`}</p>
            <div className={styles.actions}>
              <Link href={card.href}>进入 ↗</Link>
            </div>
          </section>;
        })}
        <section className={styles.card}>
          <h2>认识自己</h2>
          <p className={styles.muted}>查看档案、访谈和个人说明书。</p>
          <div className={styles.actions}><Link href="/profile">个人档案 ↗</Link>
            <Link href="/interview">短访谈 ↗</Link></div>
        </section>
        <section className={styles.card}>
          <h2>回顾过去</h2>
          <p className={styles.muted}>时间线、原始记录和历史决策。</p>
          <div className={styles.actions}><Link href="/timeline">时间线 ↗</Link>
            <Link href="/records">记录 ↗</Link></div>
        </section>
        <section className={styles.card}>
          <h2>个人 AI 助手</h2>
          <p className={styles.muted}>选材、预览后提问；授权范围始终可核对。</p>
          <div className={styles.actions}><Link href="/agent">打开助手 ↗</Link></div>
        </section>
      </div>
    </div>
  </main>;
}
