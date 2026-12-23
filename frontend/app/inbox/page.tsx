"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowRight, Inbox as InboxIcon } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { InlineAlert, PageContainer, PageHeader } from "@/components/page";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import { describe, inboxCounts, listInbox, type InboxItem } from "@/lib/chat-archive";
import { Skeleton } from "@/components/ui/skeleton";

export default function InboxPage() {
  const revision = usePersonalSessionRevision();
  const [items, setItems] = useState<InboxItem[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    void listInbox(0, controller.signal).then((value) => {
      if (!controller.signal.aborted) {
        setItems(value.items);
        setLoaded(true);
      }
    }, (failure) => {
      if (!controller.signal.aborted) {
        setError(describe(failure));
        setLoaded(true);
      }
    });
    void inboxCounts(controller.signal).then((value) => {
      if (!controller.signal.aborted) setCounts(value.by_type);
    }, () => undefined);
    return () => controller.abort();
  }, [revision]);

  const summary = [
    { label: "聊天认知", value: counts.chat_insight ?? 0 },
    { label: "档案候选", value: counts.profile_claim ?? 0 },
    { label: "来源复核", value: counts.source_review ?? 0 },
  ];

  return (
    <PageContainer>
      <PageHeader
        eyebrow="Review Inbox"
        title="待审核"
        description="这里只聚合各模块已有的待办，具体操作在对应页面完成。"
      />

      <div className="mt-6 grid grid-cols-3 gap-3 sm:max-w-lg">
        {summary.map((item) => (
          <div key={item.label} className="rounded-2xl border border-border bg-card px-4 py-3.5 shadow-xs">
            <p className="text-[24px] font-extrabold tracking-[-0.03em] text-ink tabular-nums">{item.value}</p>
            <p className="mt-0.5 text-[11.5px] font-medium text-muted-foreground">{item.label}</p>
          </div>
        ))}
      </div>

      {error && <InlineAlert className="mt-5">{error}</InlineAlert>}

      <div className="mt-6">
        {!loaded ? (
          <div className="grid gap-3">
            {[0, 1].map((item) => <Skeleton key={item} className="h-20 rounded-2xl" />)}
          </div>
        ) : items.length === 0 && !error ? (
          <Card className="grid place-items-center gap-2 border-dashed bg-card/60 px-6 py-14 text-center">
            <span className="grid size-11 place-items-center rounded-2xl bg-secondary text-faint">
              <InboxIcon className="size-5" strokeWidth={1.8} />
            </span>
            <p className="text-[13.5px] font-medium text-ink-2">目前没有需要处理的审核项。</p>
            <p className="max-w-sm text-[12.5px] text-muted-foreground">新的认知、档案候选和来源复核会汇总到这里。</p>
          </Card>
        ) : (
          <ul className="grid gap-3">
            {items.map((item) => (
              <li key={`${item.type}:${item.id}`}>
                <Card className="transition-all duration-200 hover:-translate-y-0.5 hover:border-[#ff6a3d]/40 hover:shadow-md">
                  <CardContent className="flex flex-wrap items-center justify-between gap-4 px-5 py-4">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <strong className="text-[14px] font-semibold tracking-[-0.01em] text-ink">{item.title}</strong>
                        <Badge variant="secondary">版本 {item.revision}</Badge>
                      </div>
                      <p className="mt-1.5 text-[12.5px] leading-relaxed text-muted-foreground">{item.reason}</p>
                    </div>
                    <Link
                      href={item.action_url}
                      className="inline-flex items-center gap-1.5 text-[12.5px] font-semibold text-primary hover:underline hover:underline-offset-2"
                    >
                      打开原审核页面 <ArrowRight className="size-3.5" />
                    </Link>
                  </CardContent>
                </Card>
              </li>
            ))}
          </ul>
        )}
      </div>
    </PageContainer>
  );
}
