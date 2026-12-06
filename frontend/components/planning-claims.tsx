import { PersonalSourcePicker, type SourceChoice } from "./personal-source-picker";
import styles from "@/app/records/records.module.css";

export function PlanningClaims({ selected, onChange }: {
  selected: SourceChoice[];
  onChange: (items: SourceChoice[]) => void;
}) {
  return <details className={styles.extra}>
    <summary>选择规划背景（已选 {selected.length}/5）</summary>
    <PersonalSourcePicker purpose="planning" limits={{ claim: 5 }} searchLabel="检索规划背景"
      selected={selected} onChange={onChange} />
  </details>;
}
