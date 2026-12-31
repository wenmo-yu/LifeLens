"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowRight, Feather, FolderInput, Inbox as InboxIcon } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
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
        eyebrow="待确认"
        title="待确认"
        description="需要你确认的内容会汇总到这里，具体操作在对应页面完成。"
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
          <EmptyState
            icon={InboxIcon}
            tone="default"
            title="目前没有需要确认的内容"
            description="新的认知候选、档案候选和来源复核会自动汇总到这里。它们来自你保存的记录与导入的资料，不会凭空生成。"
            steps={[
              "写一条个人记录，或导入一份对话存档",
              "在个人认知里预览并授权分析",
              "回到这里逐条确认、修订或拒绝候选",
            ]}
            action={
              <Button asChild size="sm">
                <Link href="/records?new=1">
                  <Feather className="size-3.5" /> 写一条记录
                </Link>
              </Button>
            }
            secondaryAction={
              <Button asChild size="sm" variant="secondary">
                <Link href="/import">
                  <FolderInput className="size-3.5" /> 导入资料
                </Link>
              </Button>
            }
          />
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
                      打开原页面 <ArrowRight className="size-3.5" />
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
