"use client";

import type { PersonalPlan } from "@/lib/api";
import { useState } from "react";
import styles from "../records/records.module.css";

type Action = PersonalPlan["actions"][number];

function actionConfig(item: Action) {
  return [
    item.title, item.planned_minutes, item.due_date,
    [...item.goal_ids].sort(), [...item.depends_on].sort(),
  ];
}

export function PlanVersionComparison({ plans }: { plans: PersonalPlan[] }) {
  const lines = new Map<string, PersonalPlan[]>();
  for (const plan of plans) {
    const existing = lines.get(plan.logical_key) ?? [];
    lines.set(plan.logical_key, [...existing, plan]);
  }
  return [...lines].filter(([, items]) => items.length > 1).map(([key, versions]) =>
    <VersionPair key={key} versions={versions.toSorted((left, right) => right.revision - left.revision)} />
  );
}

function VersionPair({ versions }: { versions: PersonalPlan[] }) {
  const [fromId, setFromId] = useState("");
  const [toId, setToId] = useState("");
  const from = versions.find((plan) => plan.id === fromId) ?? versions[1];
  const to = versions.find((plan) => plan.id === toId) ?? versions[0];
  const original = new Map(from.actions.map((item) => [item.id, item]));
  const next = new Map(to.actions.map((item) => [item.id, item]));
  const added = to.actions.filter((item) => !original.has(item.id));
  const removed = from.actions.filter((item) => !next.has(item.id));
  const modified = to.actions.flatMap((item) => {
    const previous = original.get(item.id);
    return previous && JSON.stringify(actionConfig(previous)) !== JSON.stringify(actionConfig(item))
      ? [{ previous, item }] : [];
  });
  const total = (version: PersonalPlan) => version.actions.reduce((sum, item) => sum + item.planned_minutes, 0);
  const label = versions[0].actions[0]?.title ?? "计划";

  return <details className={styles.extra}>
    <summary>比较计划版本 · {label}</summary>
    <div className={styles.actions}>
      <label>对比起点<select value={from.id} onChange={(event) => setFromId(event.target.value)}>
        {versions.map((plan) => <option key={plan.id} value={plan.id}>版本 {plan.revision}</option>)}
      </select></label>
      <label>对比终点<select value={to.id} onChange={(event) => setToId(event.target.value)}>
        {versions.map((plan) => <option key={plan.id} value={plan.id}>版本 {plan.revision}</option>)}
      </select></label>
    </div>
    <p>预计投入从 {total(from)} 分钟变为 {total(to)} 分钟。已记录投入继续按行动合并计算。</p>
    {!added.length && !removed.length && !modified.length && <p>行动安排一致。</p>}
    <ul className={styles.list}>
      {added.map((item) => <li key={item.id}>新增 · {item.title} · {item.planned_minutes} 分钟</li>)}
      {removed.map((item) => <li key={item.id}>移除 · {item.title} · {item.planned_minutes} 分钟</li>)}
      {modified.map(({ previous, item }) => <li key={item.id}>
        {previous.title === item.title ? item.title : `${previous.title} → ${item.title}`}
        {" · "}{previous.planned_minutes} → {item.planned_minutes} 分钟
        {previous.due_date !== item.due_date && <p>截止日期由 {previous.due_date ?? "未设置"} 改为 {item.due_date ?? "未设置"}</p>}
        {JSON.stringify(previous.goal_ids) !== JSON.stringify(item.goal_ids) && <p>关联目标有变更。</p>}
        {JSON.stringify(previous.depends_on) !== JSON.stringify(item.depends_on) && <p>前置行动有变更。</p>}
      </li>)}
    </ul>
  </details>;
}
