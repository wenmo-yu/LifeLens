"use client";

import { motion, useReducedMotion } from "motion/react";
import {
  CalendarDays,
  Check,
  Home,
  Notebook,
  Plus,
  ShieldCheck,
  Sparkles,
  Target,
  TrendingUp,
  UserRound,
  Zap,
} from "lucide-react";

const miniNav = [
  { icon: Home, active: true },
  { icon: Sparkles, active: false },
  { icon: CalendarDays, active: false },
  { icon: Target, active: false },
  { icon: Notebook, active: false },
  { icon: UserRound, active: false },
];

const tasks = [
  { title: "整理本周复盘要点", meta: "今天到期 · 45 分钟", done: true, tag: "已完成" },
  { title: "为目标拆解下一步行动", meta: "今天到期 · 30 分钟", done: false, tag: "进行中" },
  { title: "记录今天的一段经历", meta: "未指定日期 · 10 分钟", done: false, tag: "" },
];

export function ProductMockup() {
  const reduce = useReducedMotion();

  return (
    <div data-theme-scope="dark" className="relative mx-auto w-full min-w-0 max-w-[560px]">
      <div
        aria-hidden="true"
        className="absolute -inset-10 rounded-[40px] bg-[radial-gradient(closest-side,rgba(255,106,61,.22),rgba(201,242,122,.07)_60%,transparent)] blur-3xl"
      />

      <motion.div
        initial={reduce ? false : { opacity: 0, y: 28, rotateX: 7 }}
        animate={{ opacity: 1, y: 0, rotateX: 0 }}
        transition={{ duration: 0.9, delay: 0.15, ease: [0.16, 1, 0.3, 1] }}
        style={{ transformPerspective: 1200 }}
        className="relative rounded-[24px] border border-white/[0.12] bg-[#1c1711]/80 p-2 shadow-[0_50px_120px_-40px_rgba(0,0,0,.9),inset_0_1px_0_rgba(255,255,255,.08)] backdrop-blur-xl"
      >
        <div className="overflow-hidden rounded-[16px] bg-[#0b0a08]">
          {/* browser chrome */}
          <div className="flex h-9 items-center gap-1.5 border-b border-white/[0.08] bg-[#161310] px-3">
            <span className="size-2.5 rounded-full bg-[#e07a5f]" />
            <span className="size-2.5 rounded-full bg-[#f0b25c]" />
            <span className="size-2.5 rounded-full bg-[#8bbf9f]" />
            <div className="mx-auto flex h-5 items-center gap-1.5 rounded-[6px] bg-[#1d1915] px-3 text-[9.5px] font-medium text-[#a79e8e]">
              <span className="size-1.5 rounded-full bg-[#6fbf9f]" />
              lifelens.local/home
            </div>
            <span className="w-10" />
          </div>

          <div className="flex">
            {/* mini sidebar */}
            <div className="flex w-11 shrink-0 flex-col items-center gap-3 border-r border-black/[0.05] bg-[#17130e] py-3">
              <span className="grid size-6 place-items-center rounded-[7px] bg-gradient-to-br from-[#ff835f] via-[#ff6a3d] to-[#a83c16] text-[10px] font-extrabold text-[#1a0d08]">
                L
              </span>
              <div className="mt-2 flex flex-col gap-2.5">
                {miniNav.map((item, index) => (
                  <span
                    key={index}
                    className={
                      item.active
                        ? "grid size-6 place-items-center rounded-[7px] bg-white/[0.12] text-[#f39464]"
                        : "grid size-6 place-items-center rounded-[7px] text-white/30"
                    }
                  >
                    <item.icon className="size-3.5" strokeWidth={1.9} />
                  </span>
                ))}
              </div>
            </div>

            {/* dashboard */}
            <div className="min-w-0 flex-1 p-4 sm:p-5">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <p className="font-mono text-[9px] font-semibold tracking-[0.14em] text-[#a59b88] uppercase">
                    12 月 22 日 · 周一
                  </p>
                  <h3 className="mt-1.5 text-[17px] font-bold leading-tight tracking-[-0.02em] text-[#f2ecdf]">
                    今天，先做这三件事。
                  </h3>
                </div>
                <span className="grid size-7 place-items-center rounded-full bg-gradient-to-br from-[#ff835f] to-[#a83c16] text-[10px] font-bold text-[#1a0d08]">
                  我
                </span>
              </div>

              <div className="mt-4 grid grid-cols-[1.6fr_1fr] gap-2.5">
                <div className="rounded-xl border border-white/[0.08] bg-[#161310] p-3 shadow-[0_6px_18px_-12px_rgba(0,0,0,.4)]">
                  <div className="flex items-center justify-between">
                    <span className="text-[10.5px] font-bold text-[#d3cbba]">本周行动</span>
                    <span className="rounded-full bg-[#ff6a3d]/15 px-1.5 py-0.5 text-[8.5px] font-bold text-[#ff835f]">
                      3 项
                    </span>
                  </div>
                  <div className="mt-2.5 flex flex-col gap-2">
                    {tasks.map((task) => (
                      <div key={task.title} className="flex items-start gap-2">
                        <span
                          className={
                            task.done
                              ? "mt-px grid size-3.5 shrink-0 place-items-center rounded-[4px] bg-[#c9f27a] text-[#1a0d08]"
                              : "mt-px size-3.5 shrink-0 rounded-[4px] border border-white/15 bg-white"
                          }
                        >
                          {task.done ? <Check className="size-2.5" strokeWidth={3} /> : null}
                        </span>
                        <div className="min-w-0 flex-1">
                          <p
                            className={
                              task.done
                                ? "truncate text-[10.5px] font-medium text-[#a59b88] line-through"
                                : "truncate text-[10.5px] font-semibold text-[#f2ecdf]"
                            }
                          >
                            {task.title}
                          </p>
                          <p className="mt-0.5 text-[8.5px] text-[#a59b88]">{task.meta}</p>
                        </div>
                        {task.tag ? (
                          <span
                            className={
                              task.done
                                ? "shrink-0 rounded-full bg-[#c9f27a]/12 px-1.5 py-0.5 text-[8px] font-bold text-[#c9f27a]"
                                : "shrink-0 rounded-full bg-[#f0b25c]/12 px-1.5 py-0.5 text-[8px] font-bold text-[#f0b25c]"
                            }
                          >
                            {task.tag}
                          </span>
                        ) : null}
                      </div>
                    ))}
                  </div>
                </div>

                <div className="flex flex-col gap-2.5">
                  <div className="rounded-xl border border-white/[0.08] bg-[#161310] p-3 shadow-[0_6px_18px_-12px_rgba(0,0,0,.4)]">
                    <span className="text-[10.5px] font-bold text-[#d3cbba]">本周可用时间</span>
                    <div className="mt-2 flex items-center gap-2.5">
                      <div className="relative size-12 shrink-0">
                        <svg viewBox="0 0 48 48" className="size-12 -rotate-90">
                          <circle cx="24" cy="24" r="19" fill="none" stroke="#efeae0" strokeWidth="5" />
                          <motion.circle
                            cx="24"
                            cy="24"
                            r="19"
                            fill="none"
                            stroke="#c0491f"
                            strokeWidth="5"
                            strokeLinecap="round"
                            strokeDasharray={119.4}
                            initial={reduce ? false : { strokeDashoffset: 119.4 }}
                            animate={{ strokeDashoffset: 119.4 * (1 - 0.62) }}
                            transition={{ duration: 1.4, delay: 0.6, ease: [0.16, 1, 0.3, 1] }}
                          />
                        </svg>
                        <span className="absolute inset-0 grid place-items-center text-[10px] font-bold text-[#f2ecdf]">
                          62%
                        </span>
                      </div>
                      <div className="min-w-0">
                        <p className="text-[9px] leading-snug text-[#8a8172]">还可安排</p>
                        <p className="text-[11px] font-bold text-[#f2ecdf]">228 分钟</p>
                      </div>
                    </div>
                  </div>
                  <div className="rounded-xl border border-black/[0.05] bg-[#17130e] p-3 text-[#efe7d8]">
                    <div className="flex items-center gap-1.5 text-[9.5px] font-semibold text-[#f0c9ad]">
                      <Sparkles className="size-3" /> 个人助手
                    </div>
                    <p className="mt-1.5 text-[9px] leading-relaxed text-white/55">
                      “从你的记录里，我整理出 2 条新的档案候选。”
                    </p>
                  </div>
                </div>
              </div>

              <div className="mt-2.5 flex items-center gap-2 rounded-xl border border-white/[0.08] bg-[#161310] p-2.5 shadow-[0_6px_18px_-12px_rgba(0,0,0,.4)]">
                <Zap className="size-3.5 shrink-0 text-[#c0491f]" />
                <span className="flex-1 truncate text-[10px] text-[#a59b88]">写下今天发生的一件事…</span>
                <span className="grid size-5 place-items-center rounded-md bg-[#ff6a3d] text-[#1a0d08]">
                  <Plus className="size-3" strokeWidth={2.5} />
                </span>
              </div>
            </div>
          </div>
        </div>
      </motion.div>

      {/* floating chips */}
      <motion.div
        initial={reduce ? false : { opacity: 0, y: 14 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.7, delay: 0.85, ease: [0.16, 1, 0.3, 1] }}
        className="absolute -right-3 -top-5 hidden sm:block"
      >
        <motion.div
          animate={reduce ? undefined : { y: [0, -7, 0] }}
          transition={{ duration: 6, repeat: Infinity, ease: "easeInOut" }}
          className="flex items-center gap-2 rounded-xl border border-white/15 bg-[#1c1711]/85 px-3 py-2 text-[11px] font-semibold text-[#f6efe2] shadow-[0_16px_36px_-16px_rgba(0,0,0,.8)] backdrop-blur-md"
        >
          <span className="grid size-6 place-items-center rounded-lg bg-[#c9f27a]/15 text-[#c9f27a]">
            <ShieldCheck className="size-3.5" />
          </span>
          已保存到本地
        </motion.div>
      </motion.div>

      <motion.div
        initial={reduce ? false : { opacity: 0, y: 14 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.7, delay: 1.05, ease: [0.16, 1, 0.3, 1] }}
        className="absolute -bottom-6 -left-4 hidden sm:block"
      >
        <motion.div
          animate={reduce ? undefined : { y: [0, 8, 0] }}
          transition={{ duration: 7, repeat: Infinity, ease: "easeInOut", delay: 0.6 }}
          className="flex items-center gap-2.5 rounded-xl border border-white/15 bg-[#1c1711]/85 px-3 py-2.5 text-[11px] text-[#f6efe2] shadow-[0_16px_36px_-16px_rgba(0,0,0,.8)] backdrop-blur-md"
        >
          <span className="grid size-7 place-items-center rounded-lg bg-[#ff6a3d]/15 text-[#ff835f]">
            <TrendingUp className="size-4" />
          </span>
          <span className="grid leading-tight">
            <span className="font-semibold">本周复盘已生成</span>
            <span className="mt-0.5 text-[10px] text-white/45">实际投入 · 5h 20m</span>
          </span>
        </motion.div>
      </motion.div>
    </div>
  );
}
