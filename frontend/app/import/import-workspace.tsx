"use client";

import Link from "next/link";
import { FolderInput } from "lucide-react";
import { ExtractionCandidates, ExtractionReceipts } from "@/components/model-extraction";
import { PersonalModelTask, usePersonalModelCapability } from "@/components/personal-model-task";
import { SelectedItems } from "@/components/personal-source-picker";
import { SiteHeader } from "@/components/site-chrome";
import { EmptyState } from "@/components/ui/empty-state";
import {
  commitPersonalImport, deletePersonalImport, listModelImportMessages, listPersonalImports,
  personalSourceScope, previewPersonalImport, type ImportBatch, type ImportPreview,
  type ModelExtraction,
} from "@/lib/api";
import { previewSummary } from "@/lib/profile-s2";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import { useEffect, useState } from "react";
import styles from "../profile/s2.module.css";

const timestamp = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" });
type ImportSelection = { offset: number; selected: { key: string; label: string }[] };
const emptySelection: ImportSelection = { offset: 0, selected: [] };

function message(error: unknown) {
  return error instanceof Error ? error.message : "操作失败，请重试。";
}

async function readFile(file: File): Promise<{ content: string; encoding: "text" | "base64" }> {
  if (file.name.toLowerCase().endsWith(".zip")) {
    const bytes = new Uint8Array(await file.arrayBuffer());
    let binary = "";
    for (const byte of bytes) binary += String.fromCharCode(byte);
    return { content: btoa(binary), encoding: "base64" };
  }
  return { content: await file.text(), encoding: "text" };
}

export function ImportWorkspace() {
  return <ImportBody key={usePersonalSessionRevision()} />;
}

function ImportBody() {
  const modelAvailable = usePersonalModelCapability();
  const [filename, setFilename] = useState("");
  const [content, setContent] = useState("");
  const [encoding, setEncoding] = useState<"text" | "base64">("text");
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [findingIds, setFindingIds] = useState<string[]>([]);
  const [batches, setBatches] = useState<ImportBatch[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [modelBatch, setModelBatch] = useState<string | null>(null);
  const [modelSelections, setModelSelections] = useState<Record<string, ImportSelection>>({});

  async function loadBatches() {
    setBatches(await listPersonalImports());
  }

  useEffect(() => {
    let active = true;
    void listPersonalImports().then((next) => {
      if (!active) return;
      setBatches(next);
      setError("");
    }, (failure) => {
      if (active) setError(message(failure));
    });
    return () => { active = false; };
  }, []);

  async function chooseFile(file: File | undefined) {
    if (!file) return;
    setError("");
    setNotice("");
    setBusy(true);
    try {
      const input = await readFile(file);
      setFilename(file.name);
      setContent(input.content);
      setEncoding(input.encoding);
      setPreview(null);
      setFindingIds([]);
    } catch (failure) {
      setError(message(failure));
    } finally {
      setBusy(false);
    }
  }

  async function run(action: () => Promise<void | string>, ok: string) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const detail = await action();
      await loadBatches();
      setNotice(detail ?? ok);
    } catch (failure) {
      setError(message(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="site-page">
      <SiteHeader active="import" />
      <div className={styles.workspace}>
        <div className={styles.heading}>
          <h1>资料导入</h1>
          <span className={styles.muted}>在当前工作区解析 · 原文可撤回</span>
        </div>
        <div className={styles.actions}>
          <Link href="/import/wechat">导入微信聊天</Link><Link href="/conversations">会话与聊天来源</Link>
        </div>
        {error && <p role="alert" className={styles.error}>{error}</p>}
        {notice && <p role="status" className={styles.notice}>{notice}</p>}

        <section className={styles.card}>
          <h2>选择资料</h2>
          <p className={styles.muted}>支持 ChatGPT 官方导出（conversations.json / ZIP）、Codex rollout、Claude Code、WorkBuddy 的 .jsonl 会话，以及通用消息 JSON / Markdown。请只导入你有权整理的本人的资料。</p>
          <div className={styles.form}>
            <label className={styles.fileField}>
              <span className={styles.fileButton}>选择文件</span>
              <span className={styles.fileHint}>
                {filename || "点击选择文件，或把文件拖到这里"}
              </span>
              <input className={styles.fileInput} type="file" aria-label="选择导入文件" disabled={busy}
                accept=".json,.jsonl,.md,.markdown,.zip,text/plain"
                onChange={(event) => void chooseFile(event.target.files?.[0])} />
            </label>
            <div className={styles.formatChips} aria-label="支持的文件格式">
              {["ChatGPT 导出 ZIP", "conversations.json", "JSONL 会话", "Markdown / TXT", "通用消息 JSON"].map((item) => (
                <span key={item}>{item}</span>
              ))}
            </div>
            <label>
              文件名
              <input className={styles.input} value={filename} disabled={busy} onChange={(event) => {
                setFilename(event.target.value);
                setPreview(null);
                setFindingIds([]);
              }} />
            </label>
            {encoding === "base64" ? <p>ZIP 已读取。预览会显示能识别的对话和消息。</p> : <label>
              文件内容
              <textarea className={styles.textarea} value={content} disabled={busy} onChange={(event) => {
                setContent(event.target.value);
                setPreview(null);
                setFindingIds([]);
              }} />
            </label>}
            <div className={styles.actions}>
              <button className={styles.button} disabled={busy || !filename || !content}
                onClick={() => void run(async () => {
                  setPreview(await previewPersonalImport({ filename, content, encoding }));
                }, "预览已生成。")}>
                预览
              </button>
              <button className={`${styles.button} ${styles.buttonSecondary}`} disabled={busy || !preview}
                onClick={() => void run(async () => {
                  const result = await commitPersonalImport(
                    { filename, content, encoding }, crypto.randomUUID(),
                  );
                  setPreview(null);
                  setFindingIds(result.proposal_ids);
                  return `资料已保存。新增 ${result.saved_messages} 条消息，生成 ${result.proposals_created} 条候选。`;
                }, "资料已保存。")}>
                保存并生成候选
              </button>
              <button type="button" className="secondary" disabled={busy || !preview}
                onClick={() => void run(async () => {
                  await commitPersonalImport({ filename, content, encoding, create_proposals: false },
                    crypto.randomUUID());
                  setPreview(null);
                  setFindingIds([]);
                }, "原文已保存，可稍后从已保存批次继续整理。")}>
                仅保存原文
              </button>
            </div>
            {findingIds.length > 0
              ? <Link href={`/insights?${findingIds.map((id) => `finding=${encodeURIComponent(id)}`).join("&")}`}>
                去认知中心审核本次生成的 {findingIds.length} 条候选 ↗
              </Link>
              : <Link href="/insights">去认知中心查看候选 ↗</Link>}
          </div>
        </section>

        {preview && <section className={styles.card}>
          <h2>预览：{preview.filename}</h2>
          <p className={styles.muted}>{previewSummary(preview)}</p>
          {preview.unsupported.map((item) => <p className={styles.muted} key={item}>{item}</p>)}
          {preview.messages.slice(0, 20).map((item, index) => (
            <div className={styles.item} key={`${item.message_id ?? index}`}>
              <p className={styles.itemText}>{item.excerpt}</p>
              <div className={styles.meta}>
                <span>{item.role}</span><span>{item.branch}</span>
                {item.occurred_at && <span>{timestamp.format(new Date(item.occurred_at))}</span>}
              </div>
            </div>
          ))}
        </section>}

        <section className={styles.card}>
          <h2>已保存批次</h2>
          {batches.length === 0 && (
            <EmptyState
              compact
              icon={FolderInput}
              title="还没有导入的资料"
              description="选择文件并预览后，原文会保存在当前工作区，你可以逐条核对消息、生成候选，或随时撤回整批资料。"
              steps={[
                "选择一份你自己的聊天导出或 Markdown / JSON 文件",
                "点「预览」核对识别出的消息与时间",
                "确认后保存，再到个人认知里逐条审核候选",
              ]}
            />
          )}
          {batches.map((batch) => (
            <div className={styles.item} key={batch.id}>
              <p className={styles.itemText}>{batch.filename}</p>
              <div className={styles.meta}>
                <span>{batch.source_format}</span>
                <span>{String(batch.summary.message_count ?? 0)} 条消息</span>
                <span>{timestamp.format(new Date(batch.created_at))}</span>
              </div>
              <button className={`${styles.button} ${styles.buttonSecondary}`} disabled={busy}
                onClick={() => void run(() => deletePersonalImport(batch.id), "批次及衍生候选已撤回。")}>
                撤回资料
              </button>
              {modelAvailable && <button type="button" className="secondary" disabled={busy}
                aria-expanded={modelBatch === batch.id}
                onClick={() => setModelBatch((current) => current === batch.id ? null : batch.id)}>
                {modelBatch === batch.id ? "收起提取面板，稍后继续" : "选取消息进行 AI 提取"}
              </button>}
              {modelAvailable && modelBatch === batch.id && <ImportModel key={batch.id} id={batch.id}
                selection={modelSelections[batch.id] ?? emptySelection}
                onSelection={(change) => setModelSelections(
                  (current) => ({ ...current, [batch.id]: change }),
                )} />}
            </div>
          ))}
        </section>
      </div>
    </main>
  );
}

function ImportModel({ id, selection, onSelection }: {
  id: string; selection: ImportSelection; onSelection: (change: ImportSelection) => void;
}) {
  const pageSize = 20;
  const [page, setPage] = useState<Awaited<ReturnType<typeof listModelImportMessages>> | null>(null);
  const { offset, selected } = selection;
  const ids = selected.map((item) => item.key);
  const [error, setError] = useState("");
  const [pageInput, setPageInput] = useState("");
  const [branchFilter, setBranchFilter] = useState("");
  const [queryFilter, setQueryFilter] = useState("");
  const [since, setSince] = useState("");
  const [until, setUntil] = useState("");
  const [onlyUnprocessed, setOnlyUnprocessed] = useState(false);
  const queueKey = `lifelens:import-queue:${id}`;
  const [skipped, setSkipped] = useState<string[]>(() => {
    try {
      const raw = window.sessionStorage.getItem(queueKey);
      const parsed = raw ? JSON.parse(raw) as { scope: string; skipped: string[] } : null;
      if (parsed?.scope === personalSourceScope() && Array.isArray(parsed.skipped)) {
        return parsed.skipped.filter((item) => typeof item === "string");
      }
      window.sessionStorage.removeItem(queueKey);
    } catch {
      // Ignore malformed local queue state.
    }
    return [];
  });
  function saveSkipped(next: string[]) {
    setSkipped(next);
    window.sessionStorage.setItem(queueKey, JSON.stringify({
      scope: personalSourceScope(), skipped: next,
    }));
  }
  useEffect(() => {
    const controller = new AbortController();
    void listModelImportMessages(id, offset, controller.signal, {
      branch: branchFilter || undefined, query: queryFilter || undefined,
      since: since || undefined, until: until || undefined, onlyUnprocessed,
    }).then((items) => {
      if (!controller.signal.aborted) setPage(items);
    }).catch((cause) => {
      if (!controller.signal.aborted) setError(message(cause));
    });
    return () => controller.abort();
  }, [id, offset, branchFilter, queryFilter, since, until, onlyUnprocessed]);
  function resetFilters(change: () => void) {
    change();
    if (offset !== 0) onSelection({ selected, offset: 0 });
  }
  function turnPage(next: number) {
    if (next === offset) return;
    setPage(null);
    setError("");
    onSelection({ selected, offset: next });
  }
  return <section className={styles.form} aria-label="选择要发送给模型的聊天消息">
    {error && <p role="alert">{error}</p>}
    <div className={styles.actions}>
      <label>会话<input className={styles.input} value={branchFilter}
        onChange={(event) => resetFilters(() => setBranchFilter(event.target.value))} /></label>
      <label>关键词<input className={styles.input} value={queryFilter}
        onChange={(event) => resetFilters(() => setQueryFilter(event.target.value))} /></label>
      <label>起始<input className={styles.input} type="date" value={since}
        onChange={(event) => resetFilters(() => setSince(event.target.value))} /></label>
      <label>结束<input className={styles.input} type="date" value={until}
        onChange={(event) => resetFilters(() => setUntil(event.target.value))} /></label>
      <label><input type="checkbox" checked={onlyUnprocessed}
        onChange={(event) => resetFilters(() => setOnlyUnprocessed(event.target.checked))} />
        只看未处理</label>
    </div>
    {page && <p className={styles.muted}>本批共 {page.summary.total} 条 · 已采用 {page.summary.adopted} · 已分析 {page.summary.analyzed} · 待确认 {page.summary.pending} · 失败 {page.summary.failed} · 未分析 {page.summary.unprocessed} · 本次跳过 {skipped.length} · 当前筛选 {page.summary.filtered} 条</p>}
    {!page && !error && <p role="status">正在读取本批次消息…</p>}
    {page && (page.items.length ? <fieldset>
      <legend>本人主分支消息 {offset + 1}–{offset + page.items.length} / {page.total}</legend>
      {page.items.map((item) => <div className={styles.item} key={item.id}>
        <label>
          <input type="checkbox" checked={ids.includes(item.id)}
            disabled={skipped.includes(item.id) || (selected.length >= 8 && !ids.includes(item.id))}
            onChange={(event) => {
              onSelection({ offset, selected: event.target.checked
                ? [...selected, { key: item.id, label: item.content.slice(0, 100) }]
                : selected.filter((value) => value.key !== item.id) });
            }} />
          {" "}{item.content}{skipped.includes(item.id) && <small> · 本次已跳过</small>}
        </label>
      </div>)}
    </fieldset> : <p>本批次没有可选的本人主分支消息。</p>)}
    <p>已选 {selected.length}/8 条，可跨页勾选。</p>
    <SelectedItems items={selected} announce={false}
      onRemove={(key) => onSelection({ offset, selected: selected.filter((item) => item.key !== key) })} />
    <div className={styles.actions}>
      {page && offset > 0 && <button type="button" className="secondary"
        onClick={() => turnPage(Math.max(0, offset - pageSize))}>上一批消息</button>}
      {page && page.next_offset !== null && <button type="button" className="secondary"
        onClick={() => turnPage(page.next_offset!)}>下一批消息</button>}
      <button type="button" className="secondary" onClick={() => {
        setOnlyUnprocessed(true);
        onSelection({ ...selection, offset: 0 });
      }}>从下一批未处理消息继续</button>
      {onlyUnprocessed && page && page.items.some((item) => !skipped.includes(item.id)) &&
        <button type="button" className="secondary" onClick={() => {
          onSelection({ offset, selected: page.items.filter((item) => !skipped.includes(item.id))
            .slice(0, 8).map((item) => ({ key: item.id, label: item.content.slice(0, 100) })) });
        }}>选取本页前 8 条待整理消息</button>}
      {page && page.items.length > 0 && <button type="button" className="secondary" onClick={() => {
        saveSkipped([...new Set([...skipped, ...page.items.map((item) => item.id)])]);
        onSelection({ selected: selected.filter((item) =>
          !page.items.some((row) => row.id === item.key)), offset: page.next_offset ?? offset });
      }}>跳过本批（仅本次会话）</button>}
      {selected.length > 0 && <button type="button" className="secondary"
        onClick={() => onSelection({ offset, selected: [] })}>清空已选消息</button>}
    </div>
    {page && page.total > pageSize && <form className={styles.actions} onSubmit={(event) => {
      event.preventDefault();
      turnPage((Number(pageInput) - 1) * pageSize);
    }}>
      <label>跳到页码<input type="number" min={1} max={Math.ceil(page.total / pageSize)} required
        value={pageInput} onChange={(event) => setPageInput(event.target.value)} /></label>
      <button type="submit" className="secondary">跳转</button>
    </form>}
    <PersonalModelTask<ModelExtraction> key={ids.join(",")} label="预览本次 AI 提取资料"
      recoveryKey={`lifelens:extract:import:${id}`}
      selection={ids.length ? { operation: "import_extract", source_id: id, message_ids: ids } : null}
      render={(task, output, finish, _selection, receipts) =>
        <ExtractionCandidates task={task} extraction={output} receipts={receipts} finish={finish} />}
      renderReceipts={(saved) => <ExtractionReceipts saved={saved} />}
    />
  </section>;
}
