"use client";

import { SiteHeader } from "@/components/site-chrome";
import {
  answerInterview, changeInterviewStatus, createInterview, listInterviews,
  type PersonalInterview,
} from "@/lib/api";
import { useEffect, useState, type FormEvent } from "react";
import styles from "../records/records.module.css";

const DEFAULT_QUESTIONS = [
  "最近最想解决的一件事是什么？",
  "有哪些时间或精力限制？",
  "你希望三个月后有什么变化？",
];

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "操作失败，请重试。";
}

function newKey() {
  return globalThis.crypto?.randomUUID?.() ?? String(Date.now());
}

export function InterviewWorkspace() {
  return <main className="site-page">
    <SiteHeader active="interview" />
    <div className={styles.workspace}>
      <header className={styles.title}>
        <h1>可恢复访谈</h1>
        <p>逐题回答；可以跳过，也可以暂停后继续。答案仅保留在个人工作区，不会自动成为事实。</p>
      </header>
      <InterviewBody />
    </div>
  </main>;
}

function InterviewBody() {
  const [items, setItems] = useState<PersonalInterview[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [refresh, setRefresh] = useState(0);
  const selected = items.find((item) => item.id === selectedId) ?? items[0];

  useEffect(() => {
    const controller = new AbortController();
    void listInterviews(controller.signal).then((rows) => {
      if (controller.signal.aborted) return;
      setItems(rows);
      setError("");
    }, (failure) => {
      if (!controller.signal.aborted) setError(errorMessage(failure));
    });
    return () => controller.abort();
  }, [refresh]);

  async function run(action: () => Promise<unknown>, message: string) {
    setError("");
    setNotice("");
    try {
      const result = await action();
      setNotice(message);
      setRefresh((value) => value + 1);
      return result;
    } catch (failure) {
      setError(errorMessage(failure));
      return undefined;
    }
  }

  async function start(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    const questions = String(values.get("questions") || "")
      .split("\n").map((line) => line.trim()).filter(Boolean);
    const created = await run(() => createInterview({
      request_key: newKey(),
      topic: String(values.get("topic") || "").trim() || "个人访谈",
      questions: questions.length ? questions : DEFAULT_QUESTIONS,
    }), "访谈已创建。") as PersonalInterview | undefined;
    if (created) {
      setSelectedId(created.id);
      form.reset();
    }
  }

  async function saveQuestion(event: FormEvent<HTMLFormElement>, questionId: string) {
    event.preventDefault();
    if (!selected) return;
    const values = new FormData(event.currentTarget);
    const skipped = values.get("skipped") === "on";
    await run(() => answerInterview(selected.id, {
      request_key: newKey(),
      revision: selected.revision,
      question_id: questionId,
      answer: String(values.get("answer") || ""),
      skipped,
    }), skipped ? "已跳过这道题。" : "已保存答案。");
  }

  async function changeStatus(status: "active" | "paused" | "completed") {
    if (!selected) return;
    await run(() => changeInterviewStatus(selected.id, {
      revision: selected.revision, status,
    }), status === "paused" ? "访谈已暂停。" : status === "active" ? "访谈已恢复。" : "访谈已完成。");
  }

  return <div className={styles.columns}>
    <section className={styles.panel}>
      <h2>访谈列表</h2>
      <form className={styles.form} onSubmit={start}>
        <label>主题<input name="topic" maxLength={200} placeholder="例如：职业方向" /></label>
        <label>问题（每行一个）<textarea name="questions" rows={5}
          placeholder={DEFAULT_QUESTIONS.join("\n")} /></label>
        <button type="submit">开始访谈</button>
      </form>
      <ul className={styles.list}>
        {items.map((item) => <li key={item.id}>
          <button type="button" onClick={() => setSelectedId(item.id)}>
            <strong>{item.topic}</strong>
            <small>{item.status} · 已答 {item.answered_count} · 跳过 {item.skipped_count}</small>
          </button>
        </li>)}
        {!items.length && <li><small>还没有访谈。</small></li>}
      </ul>
    </section>

    <section className={styles.panel}>
      {!selected ? <p>选择或创建一个访谈，逐题填写。</p> : <>
        <div className={styles.title}>
          <h2>{selected.topic}</h2>
          <span>{selected.status} · 版本 {selected.revision}</span>
        </div>
        <p>还剩 {selected.remaining_count} 题。跳过和暂停都会保留已答内容。</p>
        <div className={styles.actions}>
          {selected.status === "active" && <button type="button" className="secondary"
            onClick={() => void changeStatus("paused")}>暂停</button>}
          {selected.status === "paused" && <button type="button" className="secondary"
            onClick={() => void changeStatus("active")}>恢复</button>}
          {selected.status !== "completed" && <button type="button" className="secondary"
            onClick={() => void changeStatus("completed")}>完成访谈</button>}
        </div>
        <div className={styles.extra}>
          {selected.questions.map((question, index) => (
            <form key={`${selected.id}-${question.id}-${selected.revision}`}
              className={styles.form} onSubmit={(event) => void saveQuestion(event, question.id)}>
              <label>{index + 1}. {question.prompt}
                <textarea name="answer" rows={3} maxLength={4000}
                  defaultValue={question.answer ?? ""}
                  disabled={selected.status === "completed" || question.skipped} />
              </label>
              <label><input type="checkbox" name="skipped" defaultChecked={question.skipped}
                disabled={selected.status === "completed" || question.skipped} /> 跳过这题</label>
              {!question.skipped && selected.status !== "completed"
                && <button type="submit">保存本题</button>}
              {question.skipped && <small>已跳过</small>}
            </form>
          ))}
        </div>
      </>}
      {error && <p className={styles.error}>{error}</p>}
      {notice && <p>{notice}</p>}
    </section>
  </div>;
}
