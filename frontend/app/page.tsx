import Link from "next/link";
import { OpenPersonalHome } from "./home/open-personal-home";
import { SiteFooter, SiteHeader } from "@/components/site-chrome";

const activities = [
  { title: "1 · 记录与导入", copy: "记录日常经历，或导入支持的聊天记录，保留原文和来源。", href: "/records" },
  { title: "2 · 整理个人档案", copy: "批量核对候选陈述，查看当前有效的偏好、约束和时间线。", href: "/profile" },
  { title: "3 · 认识自己", copy: "查看个人说明书；在 Agent 页向助手提问并回看资料来源。", href: "/agent" },
  { title: "4 · 安排目标与行动", copy: "按目标期限和资源账本安排行动，保存草稿并激活当前计划。", href: "/planning" },
  { title: "5 · 执行与复盘", copy: "记录实际投入，按周、月、年复盘并调整下一步。", href: "/review" },
  { title: "6 · 选择性导出", copy: "生成说明书、人生规划、决策备忘或受控上下文；随时撤回与删除。", href: "/review" },
];

export default function Home() {
  return (
    <main className="site-page landing-page">
      <OpenPersonalHome />
      <SiteHeader active="home" />
      <section className="landing-hero">
        <div className="landing-hero-grid">
          <div className="landing-hero-copy">
            <h1>记录经历，<br /><em>安排下一步。</em></h1>
            <p>LifeLens 是本地优先的个人成长工作台：回顾过去、认识当下、规划未来。按下面的路径从导入走到复盘；未配置模型时仍可使用手工记录、档案和计划。</p>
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
            <Link href={item.href} className="journey-card" key={item.title}>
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
