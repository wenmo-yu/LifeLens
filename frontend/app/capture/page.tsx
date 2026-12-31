"use client";

import { useState, type FormEvent } from "react";
import Link from "next/link";
import { ShieldAlert, Sparkles, Zap } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { InlineAlert, PageContainer, PageHeader } from "@/components/page";
import { createPersonalRecord, personalApiTarget } from "@/lib/api";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";

export default function CapturePage() {
  const revision = usePersonalSessionRevision();
  return <CaptureForm key={revision} />;
}

function CaptureForm() {
  const [body, setBody] = useState("");
  const [date, setDate] = useState("");
  const [source, setSource] = useState("");
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [requestKey, setRequestKey] = useState(() => crypto.randomUUID());
  const target = personalApiTarget();
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setError("");
    setBusy(true);
    try {
      await createPersonalRecord(
        { body, event_date: date || null, source_note: source.trim() || null },
        requestKey,
      );
      setSaved(true);
      setBody("");
      setRequestKey(crypto.randomUUID());
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "保存失败，请重试。");
    } finally {
      setBusy(false);
    }
  }

  return (
    <PageContainer className="max-w-[1040px]">
      <PageHeader
        eyebrow="Quick Capture"
        title="快速采集"
        description="只记录你本次主动粘贴的聊天片段、个人记录或想法。不会监听剪贴板，也不会扫描其他应用。"
      />

      {target.remote && (
        <InlineAlert tone="warn" className="mt-6">
          <ShieldAlert className="size-4 shrink-0" />
          当前工作区是远程地址（{target.label}）。保存会把内容发送到该服务器。
        </InlineAlert>
      )}

      <div className="mt-6 grid gap-5 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
        <Card>
          <CardHeader className="flex flex-row items-center gap-2.5 pb-4">
            <span className="grid size-9 place-items-center rounded-xl border border-[#ff6a3d]/35 bg-[#ff6a3d]/12 text-[#ff835f]">
              <Zap className="size-4.5" strokeWidth={1.9} />
            </span>
            <div>
              <CardTitle>
                <h2 className="text-[16px] font-bold">本次采集</h2>
              </CardTitle>
              <CardDescription className="mt-0.5 text-[12px]">保存后会成为一条个人记录，可稍后整理成档案。</CardDescription>
            </div>
          </CardHeader>
          <CardContent>
            <form className="grid gap-4" onSubmit={(event) => void save(event)}>
              <div className="grid gap-4 sm:grid-cols-[1.2fr_1fr]">
                <label className="grid gap-1.5 text-[12.5px] font-semibold text-ink-2">
                  来源说明
                  <Input
                    value={source}
                    maxLength={120}
                    required
                    onChange={(event) => setSource(event.target.value)}
                    placeholder="例如，与朋友的对话"
                    className="mt-0"
                  />
                </label>
                <label className="grid gap-1.5 text-[12.5px] font-semibold text-ink-2">
                  发生日期
                  <Input type="date" value={date} onChange={(event) => setDate(event.target.value)} className="mt-0" />
                </label>
              </div>
              <label className="grid gap-1.5 text-[12.5px] font-semibold text-ink-2">
                正文
                <Textarea
                  value={body}
                  rows={10}
                  maxLength={12_000}
                  required
                  onChange={(event) => setBody(event.target.value)}
                  placeholder="写下此刻想保存的内容…"
                  className="mt-0 min-h-[220px]"
                />
              </label>
              {!body && (
                <div className="flex flex-wrap items-center gap-1.5 text-[11.5px] text-muted-foreground">
                  <span className="mr-1">不知道写什么？点一句填入：</span>
                  {[
                    "今天完成了____，比预期更顺利（或更费劲），因为____。",
                    "我注意到自己在____时状态最好。",
                    "这周想推进____，卡在____。",
                  ].map((starter) => (
                    <button
                      key={starter}
                      type="button"
                      onClick={() => setBody(starter)}
                      className="max-w-full rounded-full border border-border bg-secondary/60 px-3 py-1 text-left text-[11.5px] font-medium text-ink-2 transition-colors hover:border-primary/50 hover:text-primary"
                    >
                      {starter}
                    </button>
                  ))}
                </div>
              )}
              <div className="flex flex-wrap items-center gap-3">
                <Button type="submit" disabled={!body.trim() || busy} className="h-10">
                  {busy ? "保存中…" : "保存为个人记录"}
                </Button>
                <span className="text-[11.5px] text-faint">{body.length} / 12000</span>
              </div>
            </form>
            {saved && (
              <p role="status" className="mt-4 rounded-xl border border-[#c9f27a]/30 bg-[#c9f27a]/12 px-3.5 py-2.5 text-[12.5px] font-medium text-[#c9f27a]">
                已保存为个人记录。可在{" "}
                <Link href="/records" className="font-semibold underline underline-offset-2">记录时间线</Link> 查看。
              </p>
            )}
            {error && <InlineAlert className="mt-4">{error}</InlineAlert>}
          </CardContent>
        </Card>

        <div className="grid content-start gap-4">
          <Card className="bg-gradient-to-br from-[#c9f27a]/8 to-card">
            <CardContent className="px-5 py-5">
              <span className="grid size-9 place-items-center rounded-xl bg-[#c9f27a]/12 text-[#c9f27a]">
                <Sparkles className="size-4.5" strokeWidth={1.9} />
              </span>
              <h3 className="mt-4 text-[14.5px] font-bold tracking-[-0.015em]">采集小提示</h3>
              <ul className="mt-3 grid gap-2.5 text-[12.5px] leading-relaxed text-muted-foreground">
                <li>· 先写事实与细节，之后整理档案时更容易核对。</li>
                <li>· 来源说明可以帮助你以后回看这段话来自哪里。</li>
                <li>· 不确定日期可以留空，时间线会把它放进“日期未填写”。</li>
              </ul>
            </CardContent>
          </Card>
          <p className="px-1 text-[11.5px] leading-relaxed text-muted-foreground">
            在桌面客户端里，也可以从托盘菜单打开快速采集。只有你点「保存为个人记录」时才会写入工作区。
          </p>
        </div>
      </div>
    </PageContainer>
  );
}
