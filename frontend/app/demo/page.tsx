import type { Metadata } from "next";
import Link from "next/link";
import { SiteFooter, SiteHeader } from "@/components/site-chrome";
import { demoStory } from "@/lib/demo-story";

export const metadata: Metadata = {
  title: "虚构案例体验 · LifeLens",
  description: "用一组明确标注为虚构的个人资料与经历，了解从自我分析到本周行动，再到职业发展的完整路径。",
};

export default function DemoPage() {
  return (
    <main className="site-page detail-page demo-page">
      <SiteHeader active="demo" />
      <section className="detail-hero demo-hero"><div><span className="site-kicker">CASE STUDY / FICTIONAL DATA</span><h1>先看一个人<br /><em>如何成长。</em></h1><p>从个人记录与已确认陈述出发，选出本次分析范围；事实由本地程序整理，洞察逐条回查依据，最后把采纳路线落到本周草稿。</p><div className="detail-hero-actions"><Link className="site-button site-button-dark" href="/home">自己动手体验 <span>↗</span></Link><a className="text-link" href="#personal-case">先看个人案例 ↓</a></div></div><aside><span>CASE FILE 001</span><strong>{demoStory.person}</strong><p>{demoStory.summary}</p><small>{demoStory.badge}</small></aside></section>

      <section className="detail-section" id="personal-case"><div className="site-section-heading"><div><span className="site-kicker">PERSONAL GROWTH / SYNTHETIC</span><h2>同一批资料，<br />三次不同的用途。</h2></div><p>以下为合成案例，只展示链路，不代表真实用户结论。</p></div><div className="demo-input-grid"><article><span>STEP 01 / 资料</span><h3>每周三晚两小时</h3><p>个人记录写明可用时间；目标写明“完成可运行的最小项目”。</p><small>事实来自本人记录与目标，不由模型改写</small></article><article><span>STEP 02 / 分析</span><h3>AI 个人说明书</h3><p>已确认事实列出来源 ID；洞察区分观察、假设与建议，并给出不确定项。</p><small>无来源的推断不会标成有依据</small></article><article><span>STEP 03 / 行动</span><h3>阶段路线 → 本周</h3><p>采纳“项目驱动学习”，生成 8 周路线与本周已校验草稿，未选方案保留为备选。</p><small>路线、草稿 ID 与分析周会一起保存</small></article></div></section>

      <section className="detail-section" id="case-input"><div className="site-section-heading"><div><span className="site-kicker">INPUT / 01</span><h2>两份输入，<br />从这里开始。</h2></div><p>以下均为虚构内容，不涉及真实个人资料。</p></div><div className="demo-input-grid"><article><span>PERSONAL EVIDENCE</span><h3>个人经历与自述</h3><p>{demoStory.statement}</p><small>来源：自述文本 · 可追溯 Evidence</small></article><article><span>TARGET JOB</span><h3>{demoStory.role}</h3><p>{demoStory.jd}</p><small>输入：岗位描述 · JD REQUIREMENTS</small></article></div></section>

      <section className="detail-section demo-profile-section"><div className="site-section-heading"><div><span className="site-kicker">PROFILE / 02</span><h2>把经历拆成<br />可引用的能力。</h2></div><p>结构化画像不是新编的履历，而是从 Evidence 中提取的条目。</p></div><div className="demo-profile-grid"><div className="demo-evidence-card"><span>原始证据 / EVIDENCE</span><blockquote>“使用 Python、FastAPI 和 LangGraph 构建过多轮 Agent；使用 Qdrant 实现 RAG 检索……”</blockquote><small>虚构演示文本 · 来源可回看</small></div><div className="demo-skills"><div><span>EXTRACTED PROFILE</span><strong>技能画像</strong></div><div>{demoStory.skills.map((skill, index) => <span key={skill}>{String(index + 1).padStart(2, "0")} / {skill}</span>)}</div><small>本案例中的单条自述只提供有限证据，因此匹配为 partial；系统不会把这些技能都当作充分掌握。</small></div></div></section>

      <section className="detail-section demo-match-section"><div className="site-section-heading"><div><span className="site-kicker">JOB FIT / 03</span><h2>岗位要求，<br />逐项对照。</h2></div><p>这里展示的是规则匹配结果，不是录用概率或真实用户准确率。</p></div><div className="demo-match-layout"><div className="demo-match-score"><span>VERIFIABLE MATCH</span><strong>{demoStory.score}</strong><p>基于此虚构示例与当前规则的匹配分数。证据不足时保留“部分匹配”，不直接写成完全胜任。</p></div><div className="demo-match-table"><div className="demo-match-head"><span>岗位要求</span><span>优先级</span><span>状态</span><span>证据</span></div>{demoStory.requirements.map((item) => <div className="demo-match-row" key={item.name}><strong>{item.name}</strong><span>{item.priority}</span><b className={`demo-status ${item.tone}`}>{item.status}</b><span>{item.evidence}</span></div>)}</div></div></section>

      <section className="detail-section demo-output-section"><div className="site-section-heading"><div><span className="site-kicker">DECISION / 04</span><h2>最后交付的，<br />不止一个分数。</h2></div><p>把缺口变成可执行行动，再固化为可下载的报告。</p></div><div className="demo-output-grid"><article><span>LEARNING PATH</span><h3>能力缺口 → 学习动作</h3><div><b>01</b><p><strong>MCP 项目实践</strong><small>做一个可演示工具，并保存项目证据。</small></p></div><div><b>02</b><p><strong>Kubernetes 基础</strong><small>完成部署练习与复盘记录。</small></p></div></article><article><span>VERSIONED REPORT</span><h3>职业报告 v1</h3><p>汇总画像、证据目录、岗位分析、能力缺口与行动建议。每次生成保留新版本，引用的 Evidence 变化后可标记历史版本为陈旧。</p><Link href="/workspace#report">在工作台生成报告 ↗</Link></article><article><span>CAREER COPILOT</span><h3>继续追问依据</h3><p>“为什么是这个方向？”“这项能力的证据在哪里？”对话会检索当前用户的 Evidence，展示引用和检索诊断。</p><Link href="/workspace#copilot">打开 Career Copilot ↗</Link></article></div></section>

      <section className="detail-end"><div><span className="site-kicker">TRY THE REAL FLOW</span><h2>示例看完，<br />现在轮到你操作。</h2><p>示例资料留在这页。进入个人主页后，可以从真实记录继续；职业发展入口仍可从侧栏进入。</p></div><Link className="site-button site-button-lime" href="/home">进入个人主页 <span>↗</span></Link></section>
      <SiteFooter />
    </main>
  );
}
