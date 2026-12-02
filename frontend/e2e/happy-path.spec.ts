import { expect, test, type Page } from "@playwright/test";

/**
 * The one path every other feature depends on:
 * evidence in -> profile -> JD match -> versioned report.
 *
 * Assertions are about observable product behaviour (a profile row appears, a
 * score is a percentage, the report has a version), not internal class names,
 * so a visual refactor does not break the suite.
 *
 * Job analysis and report generation are background runs by design, so the test
 * drives the real confirmation flow instead of pretending it is synchronous.
 */

const STATEMENT =
  "我希望寻找 AI Agent 或 LLM 应用开发岗位。使用 Python、FastAPI 和 LangGraph 构建过多轮 Agent；" +
  "使用 Qdrant 实现 RAG 检索，并通过 Docker 完成服务部署。熟悉 PostgreSQL、React 和 TypeScript。";

const JD =
  "AI Agent 开发实习生：要求熟悉 Python、FastAPI、LangGraph、RAG、PostgreSQL；了解 Docker。" +
  "具备 Kubernetes 或 MCP 项目经验者优先。";

/** Approve the pending run, wait for the worker, then open its result. */
async function completeRun(page: Page, label: string) {
  const runs = page.locator("#runs");
  // Most operations queue straight away; some wait for an explicit approval.
  // Handle both instead of hard-coding one policy.
  const approve = runs.getByRole("button", { name: "确认执行" });
  await approve.waitFor({ state: "visible", timeout: 4_000 }).catch(() => undefined);
  if (await approve.isVisible()) await approve.click();
  await expect(runs.getByRole("heading", { name: new RegExp(label) })).toContainText(
    "已完成",
    { timeout: 90_000 },
  );
  await runs.getByRole("button", { name: "打开结果" }).click();
}

test.describe("workbench happy path", () => {
  test.beforeEach(async ({ page }) => {
    page.on("pageerror", (error) => {
      throw new Error(`uncaught page error: ${error.message}`);
    });
  });

  test("evidence becomes a profile, a match score and a report", async ({ page }) => {
    await page.goto("/workspace");
    await expect(page.getByRole("heading", { name: "职业工作台" })).toBeVisible();

    // A fresh user id per run keeps tasks and profiles isolated between runs.
    await page.getByLabel("用户标识").fill(`e2e-${Date.now()}`);
    await expect(page.getByLabel("个人经历与自述")).toHaveValue("");
    await expect(page.getByLabel("岗位描述")).toHaveValue("");
    await page.getByLabel("个人经历与自述").fill(STATEMENT);
    await page.getByRole("button", { name: /导入并生成画像/ }).click();

    // A skill row appears, with a level scale rather than a bare percentage.
    const firstSkill = page.locator(".skill-list article").first();
    await expect(firstSkill).toBeVisible();
    await expect(firstSkill.locator(".level-scale i.on")).not.toHaveCount(0);
    await expect(page.locator(".profile-panel")).toContainText("条证据");

    // Profile insights replace the empty placeholder.
    await expect(page.locator(".insight-grid")).toBeVisible();
    await expect(page.getByText("导入第一段经历后，这里会生成画像洞察")).toHaveCount(0);

    // Job match runs in the background: approve it, then open the result.
    await page.getByLabel("岗位名称").fill("AI Agent 开发实习生");
    await page.getByLabel("岗位描述").fill(JD);
    await page.getByRole("button", { name: "分析匹配度" }).click();
    await completeRun(page, "岗位分析");

    await expect(page.locator(".score-card strong")).toContainText("%");
    await expect(page.locator(".score-disclaimer")).toContainText("不是录用概率");
    await expect(page.locator(".match-table .table-row").nth(1)).toBeVisible();
    await page.getByRole("button", { name: "保存 JD", exact: true }).click();
    await page.getByText("岗位收藏与对比", { exact: true }).click();
    await page.getByRole("button", { name: "编辑收藏", exact: true }).click();
    await page.getByLabel("收藏标题", { exact: true }).fill("收藏用的岗位名称");
    await page.getByRole("button", { name: "保存收藏修改", exact: true }).click();
    await expect(page.getByText("收藏用的岗位名称", { exact: true })).toBeVisible();
    await page.getByText("岗位分析历史", { exact: true }).click();
    await expect(page.locator("#matching").getByRole("link", { name: "AI Agent 开发实习生" })).toBeVisible();
    await page.getByLabel("每周学习小时").fill("5");
    await expect(page.locator(".score-card")).toContainText("岗位输入已变化");
    await expect(page.getByRole("button", { name: "生成职业报告" })).toBeDisabled();
    await page.locator("#runs").getByRole("button", { name: "打开结果" }).click();
    await expect(page.getByLabel("岗位描述")).toHaveValue(JD);
    await expect(page.getByLabel("每周学习小时")).toHaveValue("8");

    // Report, same async flow.
    await page.getByRole("button", { name: /生成职业报告|生成新版本/ }).click();
    await completeRun(page, "职业报告");
    await expect(page.locator(".report-meta")).toContainText("VERSION");
    await expect(page.locator(".report-preview article")).toHaveCount(4);
    await expect(page.locator(".report-preview")).toContainText("个人职业画像");
  });

  test("opens the result of a completed document upload", async ({ page }) => {
    await page.goto("/workspace");
    await page.getByLabel("用户标识").fill("e2e-upload-" + Date.now());
    await page.locator('input[accept=".html,.htm,.zip"]').setInputFiles({
      name: "hy4-upload.html",
      mimeType: "text/html",
      buffer: Buffer.from("<p>林澈用 Python 完成课程接口。</p><script>const marker = 'Kubernetes';</script>"),
    });

    await completeRun(page, "文档导入");

    const result = page.locator("#profile .import-result");
    await expect(result.getByRole("heading", { name: "文档导入 · 已读出文字" })).toBeVisible();
    await expect(result).toContainText("可读证据");
    await result.getByText("展开证据定位（1 条）").click();
    await result.getByRole("button", { name: "hy4-upload.html" }).click();
    await expect(result.getByText("林澈用 Python 完成课程接口。", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "根据已导入的资料更新画像" }).click();
    await expect(page.locator(".skill-list")).toContainText("Python");
    const dossier = page.locator("#dossier");
    await dossier.getByRole("button", { name: "添加经历" }).click();
    await dossier.getByLabel("名称", { exact: true }).fill("自己的项目名称");
    const bullets = dossier.getByLabel("职责与成果（每行一项）");
    await bullets.fill("原有的人工记录。");
    await dossier.getByLabel("从已有资料起草").selectOption({ index: 1 });
    await dossier.getByRole("button", { name: "预览可导入内容" }).click();
    await dossier.getByLabel("合并到").selectOption({ label: "自己的项目名称" });
    await dossier.getByRole("checkbox", { name: "林澈用 Python 完成课程接口。" }).check();
    await dossier.getByRole("button", { name: "加入选中的内容" }).click();
    await expect(dossier.getByLabel("名称", { exact: true })).toHaveValue("自己的项目名称");
    await expect(bullets).toHaveValue("原有的人工记录。\n林澈用 Python 完成课程接口。");
    await dossier.getByRole("button", { name: "确认并保存档案" }).click();
    await expect(dossier).toContainText("档案已保存");
    await page.getByLabel("用户标识").fill("e2e-next-" + Date.now());
    await expect(result).toHaveCount(0);
  });

  test("saves a dossier and opens a downloadable resume after refresh", async ({ page }) => {
    await page.goto("/workspace");
    await page.getByLabel("用户标识").fill("e2e-dossier-" + Date.now());
    const dossier = page.locator("#dossier");
    await dossier.getByLabel("姓名", { exact: true }).fill("林澈");
    await dossier.getByRole("button", { name: "添加经历" }).click();
    await dossier.getByLabel("名称", { exact: true }).fill("教学数据核对工具");
    await dossier.getByLabel("职责与成果（每行一项）").fill("使用 Python 整理并核对样例。");
    await dossier.getByRole("button", { name: "确认并保存档案" }).click();
    await expect(dossier).toContainText("档案已保存");
    const outputs = page.locator("#outputs");
    await outputs.getByRole("button", { name: "生成草稿" }).click();
    await expect(outputs.getByLabel("文档标题")).toHaveValue("林澈 · 简历");
    await outputs.getByRole("button", { name: "保存版本" }).click();
    await expect(outputs.getByRole("heading", { name: "林澈 · 简历 · 版本 1" })).toBeVisible();
    await page.reload();
    await expect(outputs.getByRole("heading", { name: "林澈 · 简历 · 版本 1" })).toBeVisible();
    const saved = page.waitForEvent("download");
    await outputs.getByRole("button", { name: "下载 DOCX" }).click();
    expect((await saved).suggestedFilename()).toMatch(/\.docx$/);
    await outputs.getByText("面试故事（STAR）", { exact: true }).click();
    await outputs.getByLabel("已确认的经历").selectOption({ label: "教学数据核对工具" });
    await outputs.getByRole("button", { name: "起草面试故事" }).click();
    await outputs.getByLabel("行动（Action）").fill("我实现了样例核对步骤。");
    await outputs.getByRole("button", { name: "保存面试故事" }).click();
    await expect(outputs.getByText("我实现了样例核对步骤。", { exact: false })).toBeVisible();
    await outputs.getByText("依据 1", { exact: true }).click();
    await expect(outputs.getByText("使用 Python 整理并核对样例。", { exact: false })).toBeVisible();
  });

  test("empty states tell the user what to do next", async ({ page }) => {
    await page.goto("/workspace");
    const copilotEmpty = page.locator("#copilot .empty").first();
    const seed = copilotEmpty.getByRole("button", { name: /用这个问题开始/ });
    await expect(seed).toBeVisible();
    await seed.click();
    await expect(page.getByPlaceholder("询问你的职业画像…")).toHaveValue(/Agent/);
  });
});

test("marketing pages reach the workbench", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("职业选择");
  await page.getByRole("link", { name: /进入工作台/ }).first().click();
  await expect(page).toHaveURL(/\/workspace$/);
});

test("browser navigation keeps desktop-only personal forms out of the Web workspace", async ({ page }) => {
  await page.goto("/workspace");
  await expect(page.getByRole("complementary", { name: "站点导航" })).toBeVisible();
  await expect(page.locator('a[href="/records"], a[href="/week"], a[href="/import"], a[href="/profile"]')).toHaveCount(0);

  await page.goto("/records");
  await expect(page.getByText("请在 LifeLens Windows 客户端使用个人记录。")).toBeVisible();
  await expect(page.getByRole("textbox", { name: "记录正文" })).toHaveCount(0);

  await page.goto("/week");
  await expect(page.getByText("请在 LifeLens Windows 客户端使用每周计划。")).toBeVisible();
  await expect(page.getByLabel("选择一周")).toHaveCount(0);

  await page.goto("/import");
  await expect(page.getByText("请在 LifeLens Windows 客户端导入本地资料。")).toBeVisible();
  await expect(page.getByRole("button", { name: "保存并生成候选" })).toHaveCount(0);

  await page.goto("/profile");
  await expect(page.getByText("请在 LifeLens Windows 客户端使用个人档案。")).toBeVisible();
  await expect(page.getByRole("heading", { name: "时序陈述与待审候选" })).toHaveCount(0);

  await page.goto("/planning");
  await expect(page.getByText("多目标计划使用私有本机数据，请在 LifeLens Windows 客户端操作。")).toBeVisible();
  await expect(page.getByRole("heading", { name: "多目标计划" })).toHaveCount(0);

  await page.goto("/review");
  await expect(page.getByText("复盘、产物和迁移使用私有本机数据，请在 LifeLens Windows 客户端操作。")).toBeVisible();
  await expect(page.getByRole("heading", { name: "产物中心" })).toHaveCount(0);

  await page.getByRole("link", { name: "返回 Web 工作台" }).click();
  await expect(page).toHaveURL(/\/workspace\/?$/);
});

test("unknown routes render the 404 page instead of a blank screen", async ({ page }) => {
  const response = await page.goto("/this-route-does-not-exist");
  expect(response?.status()).toBe(404);
  await expect(page.getByRole("heading", { name: "没有这个页面" })).toBeVisible();
});

test("Agent blocks offline submission and resumes a Run after a partial event stream", async ({ page }) => {
  let schedulerReady = false;
  const cursors: string[] = [];
  const submissions: string[] = [];
  let submitted = false;
  const runId = "agent-e2e-run";
  const sessionId = "agent-e2e-session";
  await page.context().route(/\/api\/v1\/(agent|runtime|runs|auth)(\/|\?)/, async (route) => {
    const { pathname } = new URL(route.request().url());
    const path = pathname.replace("/api/v1", "");
    const headers = {
      "access-control-allow-origin": "*",
      "access-control-allow-headers": "content-type,idempotency-key,last-event-id",
      "access-control-allow-methods": "GET,POST,OPTIONS",
    };
    if (route.request().method() === "OPTIONS") return route.fulfill({ status: 204, headers });
    const send = (json: unknown, status = 200) => route.fulfill({ json, headers, status });
    if (path === "/auth/me") return send({ user_id: "demo-user", auth_mode: "disabled" });
    if (path === "/agent/sessions") return send([{
      id: sessionId, title: "合成 Agent 会话", status: "active", head_revision: 1, runtime_generation: 1,
    }]);
    if (path === "/runtime/capabilities") return send({
      agent_runtime_enabled: true, model_provider: "demo", read_only_tools: [], write_tools: [],
    });
    if (path === "/runtime/status") return send({
      runs: {}, pending_approvals: 0,
      heartbeats: { scheduler: { healthy: schedulerReady, state: schedulerReady ? "ok" : "not_started" } },
    });
    if (path === `/agent/sessions/${sessionId}/runs`) {
      submitted = true;
      submissions.push(route.request().headers()["idempotency-key"]);
      if (submissions.length === 1) return route.abort("failed");
      return send({ id: runId, status: "queued" }, 202);
    }
    if (path === `/runs/${runId}`) {
      return send({ id: runId, event_seq: 2, status: cursors.length ? "succeeded" : "running" });
    }
    if (path === `/runs/${runId}/stream`) {
      cursors.push(route.request().headers()["last-event-id"]);
      const event = cursors.length === 1
        ? { seq: 1, event_type: "run.started", data: { attempt: 1 } }
        : { seq: 2, event_type: "run.committed", data: { stop_reason: "completed" } };
      return route.fulfill({
        headers, contentType: "text/event-stream",
        body: `id: ${event.seq}\nevent: run\ndata: ${JSON.stringify({ run_id: runId, ...event })}\n\n`,
      });
    }
    return send([]);
  });

  await page.goto("/agent");
  await page.getByRole("button", { name: "合成 Agent 会话" }).click();
  const message = page.getByRole("textbox", { name: "消息" });
  await message.fill("请核对一条证据。");
  const submit = page.getByRole("button", { name: "提交一轮" });
  await expect(submit).toBeDisabled();
  await message.press("Control+Enter");
  expect(submitted).toBe(false);
  schedulerReady = true;
  await expect(submit).toBeEnabled();
  await submit.click();
  await expect(page.locator(".agent-feedback[role='alert']")).toBeVisible();
  await expect(message).toHaveValue("请核对一条证据。");
  await submit.click();
  await expect(page.getByText("已完成", { exact: true })).toBeVisible();
  await expect(page.getByText("已完成并保存回答", { exact: true })).toBeVisible();
  expect(submissions).toHaveLength(2);
  expect(submissions[0]).toBeTruthy();
  expect(submissions[0]).toBe(submissions[1]);
  expect(cursors).toEqual(["0", "1"]);
});
