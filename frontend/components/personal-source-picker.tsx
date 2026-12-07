"use client";

import {
  SESSION_CHANGE, searchPersonalSources, type ClaimPurpose, type PersonalSourceCandidate,
} from "@/lib/api";
import { useEffect, useId, useState } from "react";
import styles from "@/app/records/records.module.css";

type Kind = PersonalSourceCandidate["source_type"];
export type SourceChoice = { id: string; kind: Kind; text: string; revision?: number; period?: string };
export type SourceLimits = Partial<Record<Kind, number>>;
export const sourceLabels: Record<Kind, string> = {
  record: "记录", claim: "陈述", goal: "目标", decision: "决策", career: "职业经历",
};
export const briefingLimits: SourceLimits = { record: 5, claim: 5, goal: 6, decision: 5, career: 5 };
const pageSize = 10;
const identity = (item: SourceChoice) => `${item.kind}:${item.id}`;

export function sourceIds(selected: SourceChoice[], kind: Kind) {
  return selected.filter((item) => item.kind === kind).map((item) => item.id);
}

export function claimVersions(selected: SourceChoice[]): Record<string, number> {
  return Object.fromEntries(selected.flatMap((item) => item.kind === "claim" && item.revision
    ? [[item.id, item.revision]] : []));
}

export function SourceCheckbox({ item, selected, limits, onChange }: {
  item: SourceChoice; selected: SourceChoice[]; limits: SourceLimits;
  onChange: (items: SourceChoice[]) => void;
}) {
  const existing = selected.find((value) => identity(value) === identity(item));
  const checked = existing !== undefined && existing.revision === item.revision;
  const periodId = useId();
  return <label className={styles.choice}>
    <input type="checkbox" checked={checked} aria-describedby={item.period ? periodId : undefined}
      disabled={!existing && sourceIds(selected, item.kind).length >= (limits[item.kind] ?? 0)}
      onChange={() => {
        const remaining = selected.filter((value) => identity(value) !== identity(item));
        onChange(checked ? remaining : [...remaining, item]);
      }} />
    <span>{item.text}{item.period && <small id={periodId} aria-hidden="true"> · {item.period}</small>}</span>
  </label>;
}

export function SelectedItems({ items, onRemove, announce = true }: {
  items: { key: string; label: string }[]; onRemove: (key: string) => void;
  announce?: boolean;
}) {
  return <div>
    {announce && <p role="status">已选 {items.length} 条资料</p>}
    {items.length > 0 && <ul className={styles.list} aria-label="已选资料">
      {items.map((item) => <li key={item.key}>
        {item.label}{" "}
        <button type="button" className="secondary" onClick={() => onRemove(item.key)}
          aria-label={`移除 ${item.label}`}>移除</button>
      </li>)}
    </ul>}
  </div>;
}

export function PersonalSourcePicker({
  selected, onChange, limits, purpose, searchLabel = "搜索我的资料", initialSearch = false,
}: {
  selected: SourceChoice[]; onChange: (items: SourceChoice[]) => void;
  limits: SourceLimits; purpose: ClaimPurpose; searchLabel?: string; initialSearch?: boolean;
}) {
  type Criteria = { query: string; kind: Kind | ""; since: string; until: string; offset: number };
  const [input, setInput] = useState<Criteria>({ query: "", kind: "", since: "", until: "", offset: 0 });
  const [criteria, setCriteria] = useState<Criteria | null>(initialSearch ? input : null);
  const [page, setPage] = useState<{ items: PersonalSourceCandidate[]; total: number; offset: number } | null>(null);
  const [error, setError] = useState("");
  const configuredTypes = (Object.keys(limits) as Kind[]);
  const typesKey = configuredTypes.join(",");
  const reuseKey = `lifelens:pick:${purpose}`;
  const [reusable, setReusable] = useState<SourceChoice[]>([]);

  useEffect(() => {
    function load() {
      try {
        const raw = window.sessionStorage.getItem(reuseKey);
        const parsed = raw ? JSON.parse(raw) as SourceChoice[] : [];
        setReusable(Array.isArray(parsed) ? parsed : []);
      } catch {
        setReusable([]);
      }
    }
    load();
    window.addEventListener(SESSION_CHANGE, load);
    return () => window.removeEventListener(SESSION_CHANGE, load);
  }, [reuseKey]);
  useEffect(() => {
    if (selected.length) window.sessionStorage.setItem(reuseKey, JSON.stringify(selected));
  }, [selected, reuseKey]);

  useEffect(() => {
    if (!criteria) return;
    const controller = new AbortController();
    const types = criteria.kind ? [criteria.kind] : typesKey.split(",") as Kind[];
    void searchPersonalSources(criteria.query.trim(), criteria.offset, pageSize, controller.signal, {
      purpose, types, since: criteria.since, until: criteria.until,
    }).then((result) => {
      if (!controller.signal.aborted) setPage(result);
    }, (failure) => {
      if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : "资料搜索失败。");
    });
    return () => controller.abort();
  }, [criteria, purpose, typesKey]);

  function move(next: Criteria) {
    setPage(null);
    setError("");
    setCriteria(next);
  }

  return <div className={styles.form}>
    {limits.claim && <p>默认搜索当前有效陈述。按日期可选历史片段，每条陈述保留一个所选版本。</p>}
    <label>本地检索<input type="search" maxLength={200} value={input.query}
      onChange={(event) => setInput({ ...input, query: event.target.value })}
      onKeyDown={(event) => {
        if (event.key === "Enter" && !event.nativeEvent.isComposing) {
          event.preventDefault();
          move({ ...input, offset: 0 });
        }
      }} /></label>
    {configuredTypes.length > 1 && <label>资料类型<select value={input.kind}
      onChange={(event) => setInput({ ...input, kind: event.target.value as Kind | "" })}>
      <option value="">全部类型</option>
      {configuredTypes.map((kind) => <option key={kind} value={kind}>{sourceLabels[kind]}</option>)}
    </select></label>}
    <div className={styles.actions}>
      <label>起始日期<input type="date" value={input.since}
        onChange={(event) => setInput({ ...input, since: event.target.value })} /></label>
      <label>结束日期<input type="date" value={input.until}
        onChange={(event) => setInput({ ...input, until: event.target.value })} /></label>
      <button type="button" className="secondary" onClick={() => move({ ...input, offset: 0 })}>
        {searchLabel}
      </button>
      {reusable.length > 0 && <button type="button" className="secondary"
        onClick={() => onChange(reusable.filter((item) => configuredTypes.includes(item.kind)))}>
        复用最近选材（{reusable.length}）
      </button>}
    </div>
    {error && <p role="alert">{error}</p>}
    {criteria && !page && !error && <p role="status">正在读取资料…</p>}
    {page && <fieldset>
      <legend>检索结果（{page.total} 条）</legend>
      <p className="muted">同一陈述本次只选择一个片段；选择另一片段会替换当前选择。历史比较请使用两次独立分析。</p>
      {page.items.length === 0 && <p>没有匹配的可用资料。</p>}
      {page.items.map((item) => <SourceCheckbox key={`${item.source_type}:${item.id}:${item.revision}`}
        item={{ kind: item.source_type, id: item.id, text: item.source_excerpt || item.label,
          revision: item.source_type === "claim" ? item.revision : undefined,
          period: item.source_type === "claim"
            ? item.valid_at ? `有效期 ${item.valid_at} 至 ${item.valid_to ?? "无结束日期"}`
              : `起始未知 · 录入 ${item.known_at?.slice(0, 10) ?? "日期未知"}`
            : item.source_type === "record" && !item.valid_at && item.known_at
              ? `按录入日期 ${item.known_at.slice(0, 10)}` : undefined }}
        selected={selected} limits={limits} onChange={onChange} />)}
      {criteria && page.offset > 0 && <button type="button" className="secondary"
        onClick={() => move({ ...criteria, offset: Math.max(0, page.offset - pageSize) })}>上一页</button>}
      {criteria && page.offset + pageSize < page.total && <button type="button" className="secondary"
        onClick={() => move({ ...criteria, offset: page.offset + pageSize })}>下一页</button>}
    </fieldset>}
    <SelectedItems items={selected.map((item) => ({
      key: identity(item), label: `${sourceLabels[item.kind]} · ${item.text}${item.period ? ` · ${item.period}` : ""}`,
    }))} onRemove={(key) => onChange(selected.filter((item) => identity(item) !== key))} />
  </div>;
}
