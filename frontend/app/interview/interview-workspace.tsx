"use client";

import { SiteHeader } from "@/components/site-chrome";
import { ExtractionCandidates, ExtractionReceipts } from "@/components/model-extraction";
import { PersonalModelTask, usePersonalModelCapability } from "@/components/personal-model-task";
import {
  SESSION_CHANGE, adoptModelFollowup, answerInterview, changeInterviewStatus, createInterview, deleteInterview,
  listInterviews, withdrawInterviewQuestion, workspaceRequestSignal,
  type FollowupCandidate, type ModelExtraction, type PersonalInterview,
} from "@/lib/api";
import { listInterviewQuestions, type InterviewQuestion } from "@/lib/intelligence";
import { useEffect, useRef, useState, type FormEvent } from "react";
import styles from "../records/records.module.css";

const DEFAULT_QUESTIONS = [
  "最近最想解决的一件事是什么？",
  "有哪些时间或精力限制？",
  "你希望三个月后有什么变化？",
];

const STATUS_TEXT: Record<string, string> = {
  active: "进行中", paused: "已暂停", completed: "已完成",
};

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "操作失败，请重试。";
}

export function InterviewWorkspace() {
  const [sessionRevision, setSessionRevision] = useState(0);
  useEffect(() => {
    const reset = () => setSessionRevision((value) => value + 1);
    window.addEventListener(SESSION_CHANGE, reset);
    return () => window.removeEventListener(SESSION_CHANGE, reset);
  }, []);

  return <main className="site-page">
    <SiteHeader active="interview" />
    <div className={styles.workspace}>
      <header className={styles.title}>
        <h1>个人访谈</h1>
        <p>用本地模板或自定义问题梳理想法。已保存的答案会保留在个人工作区。</p>
      </header>
      <InterviewBody key={sessionRevision} />
    </div>
  </main>;
}

function InterviewBody() {
  const modelAvailable = usePersonalModelCapability();
  const [items, setItems] = useState<PersonalInterview[]>([]);
  const [candidates, setCandidates] = useState<InterviewQuestion[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const running = useRef(false);
  const submission = useRef<{ key: string; input: string } | null>(null);
  const selected = items.find((item) => item.id === selectedId) ?? items[0];

  useEffect(() => {
    const controller = new AbortController();
    void listInterviews(controller.signal).then((rows) => {
      if (controller.signal.aborted) return;
      setItems(rows);
    }, (failure) => {
      if (!controller.signal.aborted) setError(errorMessage(failure));
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void listInterviewQuestions(controller.signal).then((value) => {
      if (!controller.signal.aborted) setCandidates(value.candidates);
    }, () => undefined);
    return () => controller.abort();
  }, []);

  async function startFromCandidates(topic: string, candidateIds: string[], prompts: string[]) {
    const selectedIds = candidateIds.slice(0, 5);
    const input = { topic, questions: prompts.slice(0, 5), candidate_ids: selectedIds };
    const created = await run(() => createInterview({
      ...input, request_key: requestKey({ evidenceDriven: topic, prompts: input.questions }),
    }), "已根据未解决认知开始访谈。");
    if (created) {
      submission.current = null;
      updateList(created);
      setSelectedId(created.id);
    }
  }

  async function run<T>(action: () => Promise<T>, message: string) {
    if (running.current) return undefined;
    running.current = true;
    const scope = workspaceRequestSignal();
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await action();
      if (scope.aborted) return undefined;
      setNotice(message);
      return result;
    } catch (failure) {
      if (!scope.aborted) setError(errorMessage(failure));
      return undefined;
    } finally {
      running.current = false;
      if (!scope.aborted) setBusy(false);
    }
  }

  function requestKey(payload: object) {
    const input = JSON.stringify(payload);
    if (submission.current?.input !== input) {
      submission.current = { key: crypto.randomUUID(), input };
    }
    return submission.current.key;
  }

  function updateList(item: PersonalInterview) {
    setItems((previous) => [item, ...previous.filter((row) => row.id !== item.id)]);
  }

  async function start(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    const questions = String(values.get("questions") || "")
      .split("\n").map((line) => line.trim()).filter(Boolean);
    const input = {
      topic: String(values.get("topic") || "").trim() || "个人访谈",
      questions: questions.length ? questions : DEFAULT_QUESTIONS,
    };
    const created = await run(() => createInterview({
      ...input, request_key: requestKey(input),
    }), "访谈已创建。");
    if (created) {
      submission.current = null;
      updateList(created);
      setSelectedId(created.id);
      form.reset();
    }
  }

  async function saveQuestion(event: FormEvent<HTMLFormElement>, questionId: string) {
    event.preventDefault();
    if (!selected) return;
    const button = (event.nativeEvent as SubmitEvent).submitter;
    const skipped = button instanceof HTMLButtonElement && button.value === "skip";
    const input = {
      revision: selected.revision,
      question_id: questionId,
      answer: skipped ? "" : String(new FormData(event.currentTarget).get("answer") ?? "").trim(),
      skipped,
    };
    const saved = await run(() => answerInterview(selected.id, {
      ...input, request_key: requestKey({ interviewId: selected.id, ...input }),
    }), skipped ? "已跳过这道题。" : "已保存答案。");
    if (saved) {
      submission.current = null;
      updateList(saved);
    }
  }

  async function changeStatus(status: "active" | "paused" | "completed") {
    if (!selected) return;
    if (status === "completed" && !window.confirm("完成后将锁定已保存的答案。请先保存需要保留的内容。确认完成？")) return;
    const updated = await run(() => changeInterviewStatus(selected.id, {
      revision: selected.revision, status,
    }), status === "paused" ? "访谈已暂停。" : status === "active" ? "访谈已恢复。" : "访谈已完成。");
    if (updated) updateList(updated);
  }

  async function removeQuestion(questionId: string) {
    if (!selected || !window.confirm("删除这道问题及由它产生的候选认知？")) return;
    const updated = await run(
      () => withdrawInterviewQuestion(selected.id, questionId, selected.revision),
      "已删除这道问题及其派生候选。",
    );
    if (updated) updateList(updated);
  }

  async function remove() {
    if (!selected || !window.confirm("删除这次访谈及其中的全部问题和答案？")) return;
    const removed = await run(async () => {
      await deleteInterview(selected.id, selected.revision);
      return true;
    }, "已删除本次访谈。");
    if (removed) {
      submission.current = null;
      setItems((previous) => previous.filter((row) => row.id !== selected.id));
      setSelectedId("");
    }
  }

  return <div className={styles.columns}>
    <section className={styles.panel}>
      <h2>根据未解决认知追问</h2>
      <p>以下问题来自已确认认知中的冲突、时间未知或证据不足，均附精确来源。可跳过；跳过不等于否认。</p>
      {!candidates.length && <p>当前没有待核对的认知，可自行开始访谈。</p>}
      {!!candidates.length && (() => {
        const topic = candidates[0].topic_key;
        const selectedCandidates = candidates.filter((item) => item.topic_key === topic).slice(0, 5);
        const prompts = selectedCandidates.map((item) => item.prompt);
        const candidateIds = selectedCandidates.map((item) => item.question_id);
        return <div className={styles.form}>
          <p>主题：{topic} · {candidates.length} 个待核对点</p>
          <ul>{candidates.slice(0, 6).map((item) => <li key={item.question_id}>
            {item.prompt}
            {!!item.evidence_refs.length && <small>（依据：{item.evidence_refs.join("、")}）</small>}
          </li>)}</ul>
          <button type="button" disabled={busy || loading}
            onClick={() => void startFromCandidates(topic, candidateIds, prompts)}>用这些问题开始访谈</button>
        </div>;
      })()}
      <h2>开始访谈</h2>
      <form className={styles.form} onSubmit={start}>
        <label>主题<input name="topic" maxLength={200} placeholder="例如：职业方向" /></label>
        <label>自定义问题（每行一个，留空使用模板）<textarea name="questions" rows={4}
          placeholder={DEFAULT_QUESTIONS.join("\n")} /></label>
        <button type="submit" disabled={busy || loading}>开始访谈</button>
      </form>
      <h2>访谈列表</h2>
      <ul className={styles.list}>
        {items.map((item) => <li key={item.id} id={`interview-${item.id}`}>
          <button type="button" className={item.id === selected?.id ? undefined : "secondary"}
            aria-pressed={item.id === selected?.id} disabled={busy} onClick={() => setSelectedId(item.id)}>
            <strong>{item.topic}</strong>
            <small>{STATUS_TEXT[item.status]} · 已答 {item.answered_count} · 跳过 {item.skipped_count}</small>
          </button>
        </li>)}
        {!items.length && <li><small>{loading ? "正在读取访谈…" : "还没有访谈。"}</small></li>}
      </ul>
    </section>

    <section className={styles.panel}>
      {!selected ? <p>选择或创建一个访谈，逐题填写。</p> : <>
        <div className={styles.title}>
          <h2>{selected.topic}</h2>
          <span>{STATUS_TEXT[selected.status]}</span>
        </div>
        <p>已答 {selected.answered_count} 题 · 跳过 {selected.skipped_count} 题 · 待处理 {selected.remaining_count} 题</p>
        <div className={styles.actions}>
          {selected.status === "active" && <button type="button" className="secondary"
            disabled={busy} onClick={() => void changeStatus("paused")}>暂停</button>}
          {selected.status === "paused" && <button type="button" className="secondary"
            disabled={busy} onClick={() => void changeStatus("active")}>继续回答</button>}
          {selected.status !== "completed" && <button type="button" className="secondary"
            disabled={busy} onClick={() => void changeStatus("completed")}>完成访谈</button>}
          {selected.status === "completed" && <button type="button" className="secondary"
            disabled={busy} onClick={() => void changeStatus("active")}>重新打开</button>}
          <button type="button" className="secondary" disabled={busy} onClick={() => void remove()}>
            删除访谈
          </button>
        </div>
        <div className={styles.extra}>
          {selected.questions.map((question, index) => (
            <form key={`${selected.id}-${question.id}-${question.answered_at ?? "new"}`}
              className={styles.form} onSubmit={(event) => void saveQuestion(event, question.id)}>
              <label>{index + 1}. {question.prompt}
                <textarea name="answer" rows={3} maxLength={4000} required
                  defaultValue={question.answer ?? ""}
                  readOnly={busy || selected.status !== "active" || question.status === "superseded"} />
              </label>
              {question.status === "superseded" && <small>该问题绑定的来源已变化，已失效；请刷新待核对问题。</small>}
              {question.skipped && question.status !== "superseded" && <small>已跳过{selected.status === "active" ? "，仍可补答。" : "。"}</small>}
              {question.status === "answered" && question.answer_revision && <small>
                回答版本 {question.answer_revision}{question.finding_id ? " · 已形成待确认候选" : ""}
              </small>}
              {question.status !== "superseded" && selected.status === "active" && <div className={styles.actions}>
                <button type="submit" disabled={busy}>{question.skipped ? "保存补答" : "保存本题"}</button>
                {!question.skipped && !question.answer && <button className="secondary" type="submit"
                  value="skip" formNoValidate disabled={busy}>跳过这题</button>}
              </div>}
              <button type="button" className="secondary" disabled={busy}
                onClick={() => void removeQuestion(question.id)}>删除这题</button>
            </form>
          ))}
        </div>
        {modelAvailable && selected.answered_count > 0 && <InterviewModel
          key={`${selected.id}:${selected.revision}`} interview={selected} busy={busy}
          onAdopt={(task, output) => void run(
            () => adoptModelFollowup(task, output), "追问已加入访谈。",
          ).then((item) => { if (item) updateList(item); })}
        />}
      </>}
      {error && <p role="alert" className={styles.error}>{error}</p>}
      {notice && <p role="status">{notice}</p>}
    </section>
  </div>;
}

function InterviewModel({ interview, busy, onAdopt }: {
  interview: PersonalInterview; busy: boolean;
  onAdopt: (task: string, output: FollowupCandidate) => void;
}) {
  const [selected, setSelected] = useState<string[]>([]);
  const answers = interview.questions.filter((item) => item.answer && !item.skipped);
  const source = { source_id: interview.id, question_ids: selected };
  const key = selected.join(",");
  return <section className={styles.extra} aria-label="AI 辅助访谈">
    <h3>AI 辅助访谈</h3>
    <fieldset disabled={busy} className={styles.form}>
      <legend>选择最多 6 个已保存答案</legend>
      {answers.map((item) => <div className={styles.choice} key={item.id}>
        <input id={`ai-${item.id}`} type="checkbox" checked={selected.includes(item.id)}
          disabled={selected.length >= 6 && !selected.includes(item.id)} onChange={(event) => {
            setSelected((current) => event.target.checked
              ? [...current, item.id] : current.filter((id) => id !== item.id));
          }} />
        <label htmlFor={`ai-${item.id}`}>{item.prompt}</label>
      </div>)}
    </fieldset>
    {interview.status === "active" && interview.questions.length < 20 && <PersonalModelTask<FollowupCandidate>
      key={`followup-${key}`} label="预览追问资料"
      recoveryKey={`lifelens:followup:interview:${interview.id}`}
      selection={selected.length ? { ...source, operation: "interview_followup" } : null}
      render={(task, candidate) => <>
        <h3>候选追问</h3><p>{candidate.question}</p><p>{candidate.reason}</p>
        <button type="button" disabled={busy} onClick={() => onAdopt(task, candidate)}>加入访谈</button>
      </>}
    />}
    <PersonalModelTask<ModelExtraction> key={`extract-${key}`} label="预览陈述提取资料"
      recoveryKey={`lifelens:extract:interview:${interview.id}`}
      selection={selected.length ? { ...source, operation: "interview_extract" } : null}
      render={(task, extraction, finish, _selection, receipts) =>
        <ExtractionCandidates task={task} extraction={extraction} receipts={receipts} finish={finish} />}
      renderReceipts={(saved) => <ExtractionReceipts saved={saved} />}
    />
  </section>;
}
