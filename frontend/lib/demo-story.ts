// 案例体验页使用的示例故事；只用于展示 LifeLens 的记录 → 证据 → 计划 → 投入 → 复盘链路。
export const demoStory = {
  person: "林澈",
  badge: "示例案例 · DEMO 01",
  role: "正在建立稳定节奏的个人成长者",
  summary:
    "过去半年收集了很多笔记与项目记录，却总觉得「输入很多、行动很少」。这一次，他把记录、证据、本周可用时间和实际投入放进同一条链路。",
  statement:
    "我希望把更多时间投在能留下作品的事情上，不再同时开五六个目标。本周只保留三件可执行的事，并在周五复盘实际投入。",
  records: [
    {
      id: "rec-01",
      date: "2026-12-18",
      source: "个人周记 · 图书馆",
      body: "把这段时间做过的决定按「证据 / 感受 / 结果」三栏拆开，发现真正推动我前进的是可验证的小步交付，而不是一次性大计划。",
    },
    {
      id: "rec-02",
      date: "2026-12-20",
      source: "周末回顾",
      body: "第一次看到「输入很多、实际动手很少」的落差。决定从本周开始只保留 3 个目标，并把本周可用时间定在真实可执行的 600 分钟。",
    },
    {
      id: "rec-03",
      date: "2026-12-22",
      source: "每日记录",
      body: "晚上完成一次 45 分钟的原型编码，写下 3 条可被回看的决策依据。比计划少了 15 分钟，但产出比上周更清楚。",
    },
  ],
  candidates: [
    {
      id: "claim-01",
      evidenceId: "EV-20261220-001",
      text: "我倾向于保留少量目标，并用可验证的小步交付推进。",
      source: "rec-02 · 2026-12-20",
      defaultConfirmed: true,
      note: "",
    },
    {
      id: "claim-02",
      evidenceId: "EV-20261218-004",
      text: "深度工作更容易发生在上午，下午常被碎片打断。",
      source: "rec-01 · 2026-12-18",
      defaultConfirmed: true,
      note: "",
    },
    {
      id: "claim-03",
      evidenceId: "EV-20261222-002",
      text: "我已掌握完整的项目管理与团队协作方法。",
      source: "rec-03 · 2026-12-22",
      defaultConfirmed: false,
      note: "记录里只有一次原型编码，证据不足以支持这条泛化陈述。",
    },
  ],
  actions: [
    { id: "act-1", title: "完成个人作品原型与说明", planned: 240 },
    { id: "act-2", title: "整理并确认 5 条关键经历", planned: 180 },
    { id: "act-3", title: "周五完成本周复盘与调整", planned: 90 },
  ],
} as const;
