"use client";

import { useEffect, useState } from "react";
import {
  clearConstraint, getConstraints, getDimensions, putConstraint, putDimension, type DimensionView,
} from "@/lib/api";

const CONSTRAINT_NAMES: Record<string, string> = {
  target_role: "目标岗位", location: "地点", work_mode: "工作方式",
  weekly_time: "每周时间", compensation: "薪酬期望", industry: "行业偏好", general: "其他",
};

/** Constraints and custom dimensions: display/filter only, never scoring. */
export function AssessmentProfileTools({ userId, onNotice }: {
  userId: string;
  onNotice: (text: string) => void;
}) {
  const [dimensions, setDimensions] = useState<DimensionView[]>([]);
  const [constraints, setConstraints] = useState<Array<{
    kind: string; value: string; strength: number;
  }>>([]);
  const [constraintText, setConstraintText] = useState("");
  const [constraintKind, setConstraintKind] = useState("target_role");
  const [dimensionKey, setDimensionKey] = useState("");
  const [dimensionLabel, setDimensionLabel] = useState("");

  function refresh() {
    return Promise.all([getDimensions(userId), getConstraints(userId)])
      .then(([allDimensions, allConstraints]) => {
        setDimensions(allDimensions.dimensions);
        setConstraints(allConstraints);
      });
  }

  useEffect(() => {
    void Promise.all([getDimensions(userId), getConstraints(userId)])
      .then(([allDimensions, allConstraints]) => {
        setDimensions(allDimensions.dimensions);
        setConstraints(allConstraints);
      })
      .catch(() => undefined);
  }, [userId]);

  return (
    <>
      <div className="assessment-constraints">
        <h4>约束条件（自陈，用于过滤不参与评分）</h4>
        <label>偏好类别<select value={constraintKind} onChange={(event) => {
          setConstraintKind(event.target.value);
          setConstraintText(constraints.find((item) => item.kind === event.target.value)?.value ?? "");
        }}>{Object.entries(CONSTRAINT_NAMES).map(([key, value]) =>
          <option key={key} value={key}>{value}</option>)}</select></label>
        <label>偏好内容<input value={constraintText} placeholder="例如：成都或远程"
          onChange={(event) => setConstraintText(event.target.value)} /></label>
        <button type="button" disabled={!constraintText.trim()} onClick={() => void putConstraint({
          user_id: userId, kind: constraintKind, value: constraintText.trim(), strength: 3,
        }).then(() => { setConstraintText(""); return refresh(); })
          .catch((error) => onNotice(error instanceof Error ? error.message : "保存失败"))}>
          保存约束
        </button>
        <ul>{constraints.map((row) => <li key={row.kind}>{CONSTRAINT_NAMES[row.kind] ?? row.kind} · {row.value}
          <button type="button" className="secondary" onClick={() => {
            setConstraintKind(row.kind); setConstraintText(row.value);
          }}>编辑</button>
          <button type="button" className="secondary" onClick={() => void clearConstraint(userId, row.kind)
            .then(refresh).catch(() => onNotice("清除偏好失败。"))}>清除</button>
        </li>)}</ul>
      </div>

      <div className="assessment-dimensions">
        <h4>自定义画像维度（开关只影响展示）</h4>
        <div className="dimension-form">
          <input value={dimensionKey} aria-label="维度 Key" placeholder="key，如 values_growth"
            onChange={(event) => setDimensionKey(event.target.value)} />
          <input value={dimensionLabel} aria-label="维度显示名称" placeholder="显示名称"
            onChange={(event) => setDimensionLabel(event.target.value)} />
          <button type="button" disabled={!dimensionKey.trim() || !dimensionLabel.trim()}
            onClick={() => void putDimension(userId, {
              user_id: userId, key: dimensionKey.trim(), label: dimensionLabel.trim(),
              enabled: true, value: {},
            }).then(() => { setDimensionKey(""); setDimensionLabel(""); return refresh(); })
              .catch((error) => onNotice(error instanceof Error ? error.message : "保存失败"))}>
            添加维度
          </button>
        </div>
        <ul>{dimensions.map((row) => <li key={row.key}>
          <strong>{row.label}</strong> · {row.key}
          <button type="button" className="secondary" onClick={() => void putDimension(userId, {
            user_id: userId, key: row.key, label: row.label, description: row.description,
            enabled: !row.enabled, value: row.value, evidence_ids: row.evidence_ids,
          }).then(() => refresh())
            .catch((error) => onNotice(error instanceof Error ? error.message : "保存失败"))}>
            {row.enabled ? "停用" : "启用"}
          </button>
        </li>)}</ul>
      </div>
    </>
  );
}
