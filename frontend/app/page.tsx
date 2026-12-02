import Link from "next/link";
import { SiteFooter, SiteHeader } from "@/components/site-chrome";

const activities = [
  { title: "记录与导入", copy: "记录日常经历，或导入支持的聊天记录，保留原文和来源。", href: "/records" },
  { title: "整理个人档案", copy: "审核候选陈述，了解当前有效的偏好、约束和历史变化。", href: "/profile" },
  { title: "安排目标与行动", copy: "比较目标优先级，按一周可用时间安排任务并记录实际投入。", href: "/planning" },
  { title: "复盘与导出", copy: "回顾已完成的行动，保存个人说明书、复盘报告或选定的上下文。", href: "/review" },
];

export default function Home() {
  return (
    <main className="site-page landing-page">
      <SiteHeader active="home" />
      <section className="landing-hero">
        <div className="landing-hero-grid">
          <div className="landing-hero-copy">
            <h1>记录经历，<br /><em>安排下一步。</em></h1>
            <p>LifeLens 是本地优先的个人成长工作台。整理日常记录与个人档案，用真实可用时间安排目标，并根据实际投入复盘。</p>
            <div className="landing-actions">
              <Link className="site-button site-button-dark" href="/records">开始记录 <span>↗</span></Link>
              <Link className="site-button site-button-outline" href="/timeline">打开人生时间线</Link>
              <Link className="site-button site-button-outline" href="/start">查看启动方法 <span>→</span></Link>
            </div>
          </div>
          <div className="hero-proof">
            <div className="hero-proof-head"><span>每周计划</span></div>
            <ul className="hero-proof-steps">
              <li><div><strong>设置可用时间</strong><small>查看本周容量、实际投入和剩余预留</small></div></li>
              <li><div><strong>安排一个可执行的行动</strong><small>为目标选择优先级，确认计划后占用资源</small></div></li>
              <li><div><strong>记录实际并复盘</strong><small>保存真实用时，按周、月或年查看统计</small></div></li>
            </ul>
            <Link className="text-link" href="/week">打开每周计划 ↗</Link>
          </div>
        </div>
      </section>
      <section className="landing-section landing-journey">
        <div className="landing-section-heading"><h2>个人工作区</h2></div>
        <div className="journey-grid">
          {activities.map((item) => (
            <Link href={item.href} className="journey-card" key={item.href}>
              <h3>{item.title}</h3><p>{item.copy}</p><b aria-hidden="true">↗</b>
            </Link>
          ))}
        </div>
      </section>
      <section className="landing-section landing-tech">
        <h2>职业发展</h2>
        <div className="landing-tech-right">
          <p>整理履历和职业证据，查看岗位要求、学习路径与职业报告。</p>
          <div className="landing-actions">
            <Link className="site-button site-button-dark" href="/workspace">进入工作台 <span>↗</span></Link>
            <Link className="site-button site-button-outline" href="/demo">查看职业案例 <span>→</span></Link>
          </div>
        </div>
      </section>
      <SiteFooter />
    </main>
  );
}
