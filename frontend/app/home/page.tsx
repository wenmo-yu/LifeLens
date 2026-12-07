"use client";

import Link from "next/link";
import { SiteHeader } from "@/components/site-chrome";
import {
  listArtifacts, listGoals, listPersonalRecords, listPlans, listProfileClaims,
  readLedger, type PersonalGoal, type PersonalArtifact,
} from "@/lib/api";
import { usePersonalCalendar } from "@/lib/personal-calendar";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import { useEffect, useState } from "react";
import styles from "../records/records.module.css";

type Loaded<T> = { value: T | null; failed: boolean };
type HomeData = {
  pendingClaims: Loaded<number>;
  remainingMinutes: Loaded<number | null>;
  activeGoals: Loaded<PersonalGoal[]>;
  weekActions: Loaded<number>;
  recentInsight: Loaded<string | null>;
  recentRecord: Loaded<string | null>;
  artifacts: Loaded<number>;
  recoverable: number;
};

function pending<T>(result: PromiseSettledResult<T>): Loaded<T> {
  return result.status === "fulfilled"
    ? { value: result.value, failed: false }
    : { value: null, failed: true };
}

function latestInsight(artifacts: PersonalArtifact[]): string | null {
  const manual = [...artifacts].reverse().find((item) => item.artifact_type === "ai_personal_manual");
  const insights = manual?.content.structured?.insights;
  if (!Array.isArray(insights) || insights.length === 0) return null;
  const first = insights[0] as { text?: unknown };
  return typeof first.text === "string" ? first.text : null;
}

export default function PersonalHome() {
  const revision = usePersonalSessionRevision();
  const calendar = usePersonalCalendar();
  const week = calendar?.data?.window.week_start;
  const [data, setData] = useState<HomeData | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    void Promise.allSettled([
      listProfileClaims(), week ? readLedger(week) : Promise.reject(new Error("周历不可用")),
      listGoals(controller.signal), week ? listPlans(week, controller.signal) : Promise.reject(new Error("周历不可用")),
      listArtifacts(), listPersonalRecords(0, 1, controller.signal),
    ]).then(([claims, ledger, goals, plans, artifacts, records]) => {
      if (controller.signal.aborted) return;
      const claimData = pending(claims);
      const goalData = pending(goals);
      const planData = pending(plans);
      const artifactData = pending(artifacts);
      const recoverable = typeof window === "undefined" ? 0 : Object.keys(window.sessionStorage)
        .filter((key) => key.startsWith("lifelens:model:")).length;
      setData({
        pendingClaims: {
          value: claimData.value?.filter((item) => item.approval_status === "proposed").length ?? null,
          failed: claimData.failed,
        },
        remainingMinutes: pending(ledger).value
          ? { value: pending(ledger).value!.available_minutes, failed: false }
          : { value: null, failed: true },
        activeGoals: {
          value: goalData.value?.filter((item) => item.status === "active") ?? null,
          failed: goalData.failed,
        },
        weekActions: {
          value: planData.value?.reduce((total, plan) =>
            total + plan.actions.filter((action) => !action.completed).length, 0) ?? null,
          failed: planData.failed,
        },
        recentInsight: {
          value: artifactData.value ? latestInsight(artifactData.value) : null,
          failed: artifactData.failed,
        },
        recentRecord: {
          value: pending(records).value?.[0]?.body.slice(0, 100) ?? null,
          failed: records.status === "rejected",
        },
        artifacts: {
          value: artifactData.value?.length ?? null, failed: artifactData.failed,
        },
        recoverable,
      });
    });
    return () => controller.abort();
  }, [week, revision]);

  const number = (item: Loaded<number | null>, empty: string) =>
    item.failed ? "读取失败，请检查登录状态" : item.value === null ? empty : String(item.value);

  return <main className="site-page">
    <SiteHeader active="workspace" />
    <div className={styles.workspace}>
      <header className={styles.heading}>
        <h1>我的主页</h1>
        <span className={styles.muted}>从已有记录继续，而不是从空白页面开始</span>
      </header>
      {!week && <p role="status">正在读取账户周历…</p>}
      {calendar?.error && <p role="alert" className={styles.error}>{calendar.error}</p>}
      {data && <div className={styles.grid}>
        <section className={styles.card}>
          <h2>待确认资料</h2>
          <p className={styles.muted}>{number(data.pendingClaims, "没有待确认陈述")} 条待你决定</p>
          <div className={styles.actions}><Link href="/profile">去核对 ↗</Link></div>
        </section>
        <section className={styles.card}>
          <h2>本周剩余时间</h2>
          <p className={styles.muted}>{number(data.remainingMinutes, "尚未设置本周容量")} 分钟</p>
          <div className={styles.actions}><Link href="/week">查看周历 ↗</Link></div>
        </section>
        <section className={styles.card}>
          <h2>当前发展目标</h2>
          {data.activeGoals.failed ? <p className={styles.muted}>读取失败，请检查登录状态</p>
            : data.activeGoals.value?.length ? <ul>
              {data.activeGoals.value.slice(0, 3).map((goal) => <li key={goal.id}>{goal.title}</li>)}
            </ul> : <p className={styles.muted}>还没有进行中的目标</p>}
          <div className={styles.actions}><Link href="/planning">整理目标 ↗</Link></div>
        </section>
        <section className={styles.card}>
          <h2>本周行动</h2>
          <p className={styles.muted}>{number(data.weekActions, "还没有未完成行动")} 项待执行</p>
          <div className={styles.actions}><Link href="/week">打开本周计划 ↗</Link></div>
        </section>
        <section className={styles.card}>
          <h2>最近个人洞察</h2>
          <p className={styles.muted}>{data.recentInsight.failed ? "读取失败，请检查登录状态"
            : data.recentInsight.value ?? "还没有保存的 AI 说明书"}</p>
          <div className={styles.actions}><Link href="/review">阅读产物 ↗</Link></div>
        </section>
        <section className={styles.card}>
          <h2>最近重要经历</h2>
          <p className={styles.muted}>{data.recentRecord.failed ? "读取失败，请检查登录状态"
            : data.recentRecord.value ?? "还没有个人记录"}</p>
          <div className={styles.actions}><Link href="/timeline">回看时间线 ↗</Link></div>
        </section>
        <section className={styles.card}>
          <h2>本机待恢复任务</h2>
          <p className={styles.muted}>{data.recoverable} 项（仅本浏览器会话）</p>
          <div className={styles.actions}><Link href="/agent">查看助手 ↗</Link></div>
        </section>
        <section className={styles.card}>
          <h2>产物与下一步</h2>
          <p className={styles.muted}>{number(data.artifacts, "还没有产物")} 项可继续处理</p>
          <div className={styles.actions}><Link href="/review">回顾与导出 ↗</Link></div>
        </section>
      </div>}
    </div>
  </main>;
}
