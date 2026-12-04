import { useState } from "react";
import { PersonalSourcePicker } from "./personal-source-picker";
import styles from "@/app/records/records.module.css";

export function PlanningClaims({ selected, onChange }: {
  selected: string[];
  onChange: (ids: string[]) => void;
}) {
  const [labels, setLabels] = useState<Record<string, string>>({});
  return <details className={styles.extra}>
    <summary>选择规划背景（已选 {selected.length}/5）</summary>
    <PersonalSourcePicker purpose="planning" limits={{ claim: 5 }} searchLabel="检索规划背景"
      selected={selected.map((id) => ({ kind: "claim", id, text: labels[id] ?? `已选陈述 ${id.slice(0, 8)}` }))}
      onChange={(items) => {
        setLabels(Object.fromEntries(items.map((item) => [item.id, item.text])));
        onChange(items.map((item) => item.id));
      }} />
  </details>;
}
