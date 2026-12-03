import { searchPersonalSources, type PersonalSourceCandidate } from "@/lib/api";
import { useEffect, useState, type FormEvent } from "react";
import styles from "@/app/records/records.module.css";

const pageSize = 10;

export function PlanningClaims({ selected, onChange }: {
  selected: string[];
  onChange: (ids: string[]) => void;
}) {
  const [criteria, setCriteria] = useState<{ query: string; offset: number } | null>(null);
  const [results, setResults] = useState<{ items: PersonalSourceCandidate[]; total: number }>();
  const [error, setError] = useState("");
  useEffect(() => {
    if (!criteria) return;
    const controller = new AbortController();
    void searchPersonalSources(criteria.query, criteria.offset, pageSize, controller.signal, {
      purpose: "planning", types: ["claim"],
    }).then((page) => {
      if (!controller.signal.aborted) setResults(page);
    }).catch((failure: unknown) => {
      if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : "读取规划背景失败。");
    });
    return () => controller.abort();
  }, [criteria]);

  function move(query: string, offset: number) {
    setError("");
    setResults(undefined);
    setCriteria({ query, offset });
  }

  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    move(String(new FormData(event.currentTarget).get("query") ?? "").trim(), 0);
  }

  return <details className={styles.extra}>
    <summary>选择规划背景（已选 {selected.length}/5）</summary>
    <form className={styles.form} onSubmit={search}>
      <label>检索允许用于规划的陈述<input name="query" type="search" maxLength={200} /></label>
      <button type="submit" className="secondary">检索规划背景</button>
    </form>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {criteria && !results && !error && <p role="status">正在读取规划背景…</p>}
    {results && (results.items.length > 0 ? <ul className={styles.list}>
      {results.items.map((item) => <li key={item.id}><label className={styles.choice}>
        <input type="checkbox" checked={selected.includes(item.id)}
          disabled={selected.length >= 5 && !selected.includes(item.id)} onChange={(event) =>
            onChange(event.target.checked ? [...selected, item.id] : selected.filter((id) => id !== item.id))} />
        <span>{item.source_excerpt}</span>
      </label></li>)}
    </ul> : <p>没有匹配的陈述。</p>)}
    <div className={styles.actions}>
      {criteria && results && criteria.offset > 0 && <button type="button" className="secondary"
        onClick={() => move(criteria.query, Math.max(0, criteria.offset - pageSize))}>上一页</button>}
      {criteria && results && criteria.offset + pageSize < results.total && <button type="button" className="secondary"
        onClick={() => move(criteria.query, criteria.offset + pageSize)}>下一页</button>}
      {selected.length > 0 && <button type="button" className="secondary" onClick={() => onChange([])}>清空已选背景</button>}
    </div>
  </details>;
}
