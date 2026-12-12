"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { SiteHeader } from "@/components/site-chrome";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import { describe, inboxCounts, listInbox, type InboxItem } from "@/lib/chat-archive";
import styles from "../records/records.module.css";

export default function InboxPage() {
  const revision = usePersonalSessionRevision();
  const [items, setItems] = useState<InboxItem[]>([]);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    void listInbox(0, controller.signal).then((value) => {
      if (!controller.signal.aborted) setItems(value.items);
    }, (failure) => { if (!controller.signal.aborted) setError(describe(failure)); });
    void inboxCounts(controller.signal).then((value) => {
      if (!controller.signal.aborted) setCounts(value.by_type);
    }, () => undefined);
    return () => controller.abort();
  }, [revision]);
  return <main className="site-page">
    <SiteHeader active="profile" />
    <div className={styles.workspace}>
      <h1>待审核</h1>
      <p>这里只聚合各模块已有的待办，具体操作在对应页面完成。</p>
      <p>聊天认知 {counts.chat_insight ?? 0} 项 · 档案候选 {counts.profile_claim ?? 0} 项 · 来源复核 {counts.source_review ?? 0} 项</p>
      {error && <p role="alert" className={styles.error}>{error}</p>}
      <ul className={styles.list}>{items.map((item) => <li key={`${item.type}:${item.id}`}>
        <strong>{item.title}</strong> · {item.reason} · 版本 {item.revision}
        <Link href={item.action_url}>打开原审核页面</Link>
      </li>)}</ul>
      {!items.length && !error && <p>目前没有需要处理的审核项。</p>}
    </div>
  </main>;
}
