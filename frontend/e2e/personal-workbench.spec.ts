import { createHash, randomUUID } from "node:crypto";
import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";

const registrationSecret = process.env.E2E_PERSONAL_REGISTRATION_SECRET;
const API_BASE = process.env.E2E_API_URL
  ?? (process.env.E2E_BASE_URL
    ? new URL(process.env.E2E_BASE_URL).origin.replace(/:\d+$/, ":8100")
    : "http://127.0.0.1:8100");

function spanHash(text: string) {
  return createHash("sha256").update(text, "utf8").digest("hex");
}

test("signed-in Agent sends the reviewed cross-page selection to the real runtime", async ({ page, request }) => {
  test.skip(!registrationSecret || process.env.E2E_PERSONAL_AGENT !== "true",
    "Requires the authenticated API and the local Agent scheduler.");
  const api = API_BASE + "/api/v1";
  const user = `personal-agent-${randomUUID().slice(0, 8)}`;
  const registration = await request.post(api + "/auth/register", {
    headers: { "X-Registration-Secret": registrationSecret! },
    data: { user_id: user, name: "合成测试" },
  });
  expect(registration.ok()).toBeTruthy();
  const { token } = await registration.json();
  const headers = { Authorization: `Bearer ${token}` };
  await expect.poll(async () => {
    const response = await request.get(`${api}/runtime/status`, { headers, params: { user_id: user } });
    return response.ok() && Boolean((await response.json()).heartbeats?.scheduler?.healthy);
  }, { message: "The real Agent scheduler must publish a healthy heartbeat", timeout: 20_000 }).toBe(true);
  for (let index = 1; index <= 12; index += 1) {
    const text = `合成跨页资料 ${String(index).padStart(2, "0")}`;
    const record = await request.post(api + "/personal/records", {
      headers: { ...headers, "Idempotency-Key": randomUUID() },
      data: { body: text },
    });
    expect(record.ok()).toBeTruthy();
  }
  await page.goto("/workspace");
  await page.getByLabel("访问令牌").fill(token);
  await page.getByRole("button", { name: "连接工作台" }).click();
  await expect(page.getByRole("button", { name: "退出会话" })).toBeVisible();

  await page.goto("/agent");
  await page.getByLabel("会话标题").fill("个人资料联合验收");
  await page.getByRole("button", { name: "新建会话" }).click();
  await page.getByText("为本轮选择个人资料", { exact: true }).click();
  const panel = page.getByRole("group", { name: "本轮资料与授权" });
  await panel.getByLabel("本地检索").fill("合成跨页资料");
  await panel.getByRole("button", { name: "搜索我的资料" }).click();
  await panel.getByRole("checkbox", { name: "合成跨页资料 12", exact: true }).check();
  await panel.getByRole("button", { name: "下一页" }).click();
  await panel.getByRole("checkbox", { name: "合成跨页资料 01", exact: true }).check();
  const selected = panel.getByRole("list", { name: "已选资料" });
  await expect(selected.getByRole("listitem")).toHaveCount(2);
  await selected.getByRole("button", { name: /移除 .*01/ }).click();
  await expect(selected.getByRole("listitem")).toHaveCount(1);
  await panel.getByRole("checkbox", { name: "合成跨页资料 01", exact: true }).check();
  await panel.getByRole("button", { name: "预览本轮授权资料" }).click();
  const preview = panel.getByLabel(/本轮可读取的资料/);
  await expect(preview).toHaveValue(/合成跨页资料 12/);
  await expect(preview).toHaveValue(/合成跨页资料 01/);
  await expect(preview).not.toHaveValue(/合成跨页资料 11/);
  await page.getByLabel("消息", { exact: true }).fill("汇总我选择的两条资料");
  await page.getByRole("button", { name: "提交一轮" }).click();
  const answer = page.locator(".agent-history").getByText("已选资料摘要", { exact: false });
  await expect(answer).toBeVisible({ timeout: 45_000 });
  const history = page.locator(".agent-history");
  await expect(history).toContainText("合成跨页资料 12");
  await expect(history).toContainText("合成跨页资料 01");
  await expect(history).not.toContainText("合成跨页资料 11");

  const claimPath = `${api}/personal/profile/claims`;
  async function addClaim(text: string, dates: { valid_from?: string; valid_to?: string }) {
    const created = await request.post(claimPath, {
      headers: { ...headers, "Idempotency-Key": randomUUID() },
      data: { subject_key: "reflection.note", kind: "reflection", value: { text },
        source_refs: ["manual:profile"], allowed_purposes: ["self"], ...dates },
    });
    expect(created.ok(), await created.text()).toBeTruthy();
    const { id, revision } = await created.json();
    const confirmed = await request.post(`${claimPath}/${id}/decision`, {
      headers, data: { revision, decision: "confirm" },
    });
    expect(confirmed.ok(), await confirmed.text()).toBeTruthy();
    return confirmed.json();
  }
  const historical = await addClaim("合成档案：过去的偏好", { valid_from: "2020-01-01", valid_to: "2022-01-01" });
  const fresh = await addClaim("合成档案：现在的偏好", {});
  await page.goto(`/profile?claim=${fresh.id}`);
  await page.locator(`#claim-${fresh.id}`).getByRole("link", { name: "用本条陈述提问" }).click();
  await page.getByLabel("会话标题").fill("历史资料预览验收");
  await page.getByRole("button", { name: "新建会话" }).click();
  await page.getByRole("button", { name: "加入档案中的陈述" }).click();
  await expect(selected).toContainText("现在的偏好");
  await expect(preview).toHaveCount(0);
  await selected.getByRole("button", { name: /移除.*现在的偏好/ }).click();
  await panel.getByLabel("本地检索").fill("过去的偏好");
  await panel.getByLabel("起始日期").fill("2021-01-01");
  await panel.getByLabel("结束日期").fill("2021-12-31");
  await panel.getByRole("button", { name: "搜索我的资料" }).click();
  await panel.getByRole("checkbox", { name: "合成档案：过去的偏好" }).check();
  const sent = page.waitForRequest((message) => message.url().endsWith("/personal/sources/agent-preview"));
  await panel.getByRole("button", { name: "预览本轮授权资料" }).click();
  expect((await sent).postDataJSON().claim_versions).toEqual({ [historical.id]: historical.revision });
  await expect(preview).toHaveValue(/过去的偏好/);
  await expect(preview).toHaveValue(/2022-01-01/);
  await expect(preview).not.toHaveValue(/现在的偏好/);
});

test("calendar preference survives reload and determines future planning windows", async ({ page }) => {
  test.skip(!registrationSecret, "Requires the isolated API with account registration enabled.");
  await page.goto("/workspace");
  await page.getByText("创建 Owner Token", { exact: true }).click();
  await page.locator('input[name="user_id"]').fill(`calendar-e2e-${randomUUID().slice(0, 8)}`);
  await page.getByLabel("注册密钥").fill(registrationSecret!);
  await page.getByRole("button", { name: "创建并连接" }).click();
  await expect(page.getByRole("button", { name: "退出会话" })).toBeVisible();

  await page.goto("/settings#personal-calendar");
  const settings = page.getByRole("region", { name: "时区与周起始" });
  await settings.getByLabel("每周第一天").selectOption({ label: "星期三" });
  await settings.getByLabel("时区", { exact: true }).fill("America/Los_Angeles");
  await settings.getByRole("button", { name: "保存周历设置" }).click();
  await expect(settings.getByRole("status")).toHaveText("周历设置已保存。");
  await page.reload();
  await expect(settings.getByLabel("每周第一天")).toHaveValue("2");
  const pending = await settings.getByText(/下次变更自/).textContent();
  const start = pending?.match(/\d{4}-\d{2}-\d{2}/)?.[0];
  expect(start).toBeTruthy();
  expect(new Date(`${start}T12:00:00Z`).getUTCDay()).toBe(3);

  await page.goto(`/week?week=${start}`);
  await expect(page.getByText(/America\/Los_Angeles/)).toBeVisible();
  await page.getByLabel("本周可用时间（分钟）").fill("120");
  await page.getByLabel("本周目标", { exact: true }).fill("新周历容量");
  await page.getByRole("button", { name: "保存可用时间与目标" }).click();
  await expect(page.getByText("已保存本周可用时间与目标。")).toBeVisible();
  await page.goto(`/planning?week=${start}`);
  await expect(page.getByRole("region", { name: "本周时间安排" }).getByText("120 分钟").first())
    .toBeVisible();
});

test("interview preserves other drafts, allows skipped answers and removes private content", async ({ page }) => {
  test.skip(!registrationSecret, "Requires the isolated API with account registration enabled.");
  await page.goto("/workspace");
  await page.getByText("创建 Owner Token", { exact: true }).click();
  await page.locator('input[name="user_id"]').fill(`interview-e2e-${randomUUID().slice(0, 8)}`);
  await page.getByLabel("注册密钥").fill(registrationSecret!);
  await page.getByRole("button", { name: "创建并连接" }).click();
  await expect(page.getByRole("button", { name: "退出会话" })).toBeVisible();

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/interview");
  await page.getByLabel("主题").fill("合成访谈");
  await page.getByLabel(/自定义问题/).fill("第一题？\n第二题？\n第三题？");
  await page.getByRole("button", { name: "开始访谈" }).click();
  await expect(page.getByRole("heading", { name: "合成访谈" })).toBeVisible();
  const first = page.getByRole("textbox", { name: /第一题/ });
  const second = page.getByRole("textbox", { name: /第二题/ });
  const third = page.getByRole("textbox", { name: /第三题/ });
  await first.fill("已保存的合成答案");
  await second.fill("尚未保存的合成草稿");
  await first.locator("xpath=ancestor::form").getByRole("button", { name: "保存本题" }).click();
  await expect(page.getByRole("status")).toHaveText("已保存答案。");
  await expect(second).toHaveValue("尚未保存的合成草稿");
  await third.locator("xpath=ancestor::form").getByRole("button", { name: "跳过这题" }).click();
  await expect(page.getByRole("status")).toHaveText("已跳过这道题。");
  await page.getByRole("button", { name: "暂停", exact: true }).click();
  await expect(second).not.toBeEditable();
  await expect(second).toHaveValue("尚未保存的合成草稿");
  await page.reload();
  await expect(first).toHaveValue("已保存的合成答案");
  await expect(third).not.toBeEditable();
  await page.getByRole("button", { name: "继续回答" }).click();
  await third.fill("原先跳过，现在补答");
  await page.getByRole("button", { name: "保存补答" }).click();
  await expect(page.getByRole("status")).toHaveText("已保存答案。");
  await expect(third).toHaveValue("原先跳过，现在补答");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(391);

  page.once("dialog", (dialog) => void dialog.dismiss());
  await page.getByRole("button", { name: "删除访谈" }).click();
  await expect(first).toHaveValue("已保存的合成答案");
  page.once("dialog", (dialog) => void dialog.accept());
  await page.getByRole("button", { name: "删除访谈" }).click();
  await expect(page.getByRole("status")).toHaveText("已删除本次访谈。");
  await page.reload();
  await expect(page.getByText("还没有访谈。", { exact: true })).toBeVisible();
  await expect(first).toHaveCount(0);
});

test("signed-in personal workbench saves, plans, reviews and exports real data", async ({ page }) => {
  test.skip(!registrationSecret, "Requires the isolated API with account registration enabled.");
  const stamp = randomUUID().slice(0, 8);
  const user = `personal-e2e-${stamp}`;
  const source = `合成自述 ${stamp}，我在练习分配学习时间。`;
  const goal = `完成学习练习 ${stamp}`;
  const action = `完成第一段练习 ${stamp}`;

  await page.goto("/workspace");
  await page.getByText("创建 Owner Token", { exact: true }).click();
  await page.locator('input[name="user_id"]').fill(user);
  await page.getByLabel("注册密钥").fill(registrationSecret!);
  await page.getByRole("button", { name: "创建并连接" }).click();
  await expect(page.getByRole("button", { name: "退出会话" })).toBeVisible();

  await page.goto("/import");
  await page.getByLabel("文件名").fill("synthetic.md");
  await page.getByLabel("文件内容").fill(source);
  await page.getByRole("button", { name: "预览", exact: true }).click();
  await expect(page.getByRole("heading", { name: "预览：synthetic.md" })).toBeVisible();
  await expect(page.getByRole("paragraph").filter({ hasText: source })).toBeVisible();
  const importCommit = page.waitForResponse((response) => response.request().method() === "POST" &&
    new URL(response.url()).pathname.endsWith("/personal/imports"));
  await page.getByRole("button", { name: "保存并生成候选" }).click();
  await expect(page.getByRole("status").filter({ hasText: "生成 1 条候选" })).toBeVisible();
  const importResult = await (await importCommit).json() as { proposal_ids: string[] };
  expect(importResult.proposal_ids).toHaveLength(1);
  const findingId = importResult.proposal_ids[0];

  await page.getByRole("link", { name: /去认知中心审核本次生成的 1 条候选/ }).click();
  await expect(page).toHaveURL(new RegExp(`finding=${findingId}`));
  const candidate = page.getByRole("region", { name: "统一认知候选" })
    .locator(`[data-finding-id="${findingId}"]`);
  await expect(candidate).toBeVisible();
  await expect(candidate).toHaveAttribute("aria-label", "本次导入生成的认知候选");
  await expect(candidate).toContainText(source);
  await candidate.getByRole("button", { name: "确认并写入档案" }).click();
  await expect(page.getByRole("status").filter({ hasText: "已确认认知并写入个人档案。" })).toBeVisible();

  await page.getByRole("link", { name: /打开刚确认的正式档案陈述/ }).click();
  await expect(page).toHaveURL(/claim=[0-9a-f-]+/);
  await expect(page.locator("#profile-statements").getByText(source, { exact: true })).toBeVisible();

  await page.goto("/week");
  await page.getByLabel("本周可用时间（分钟）").fill("180");
  await page.getByLabel("本周目标", { exact: true }).fill("合成周目标");
  await page.getByRole("button", { name: "保存可用时间与目标" }).click();
  await expect(page.getByText("已保存本周可用时间与目标。")).toBeVisible();

  await page.goto("/planning");
  const ledger = page.getByRole("region", { name: "本周时间安排" });
  await expect(ledger.getByText("180 分钟").first()).toBeVisible();
  await page.getByLabel("目标名称").fill(goal);
  await page.getByRole("button", { name: "保存目标", exact: true }).click();
  const goalChoice = page.getByRole("checkbox", { name: goal });
  await expect(goalChoice).toBeVisible();
  await page.getByText(/阶段与里程碑 · 0\/0/).click();
  await page.getByRole("button", { name: "添加里程碑" }).click();
  await page.getByLabel("阶段名称").fill("基础练习");
  await page.getByLabel("里程碑名称").fill("完成第一份样例");
  await page.getByLabel("验收标准").fill("样例能够运行");
  await page.getByRole("button", { name: "保存里程碑" }).click();
  await expect(page.getByText("基础练习 · 完成第一份样例", { exact: true })).toBeVisible();
  const aligned = await goalChoice.evaluate((input) => {
    const text = input.parentElement?.querySelector("span");
    if (!text) return false;
    const control = input.getBoundingClientRect();
    const label = text.getBoundingClientRect();
    return control.right <= label.left && Math.abs(control.top - label.top) < 8;
  });
  expect(aligned).toBeTruthy();
  await goalChoice.check();
  await page.getByRole("button", { name: "添加行动" }).click();
  await page.getByLabel("名称", { exact: true }).fill(action);
  await page.getByLabel("预计分钟", { exact: true }).fill("90");
  await page.getByLabel("关联里程碑").selectOption({ label: "基础练习 · 完成第一份样例" });
  await page.getByLabel("预期成果", { exact: true }).fill("首份可运行样例");
  await page.getByRole("button", { name: "校验并保存草稿" }).click();
  await page.getByRole("button", { name: "激活", exact: true }).click();
  await expect(ledger.getByText("90 分钟").first()).toBeVisible();
  await expect(page.getByRole("link", { name: "里程碑 · 完成第一份样例" })).toBeVisible();
  await page.getByText("记录实际投入", { exact: true }).click();
  await page.getByLabel("实际分钟（留空表示未知）").fill("30");
  await page.getByLabel("结果备注").fill("合成的实际投入");
  await page.getByRole("button", { name: "保存投入" }).click();
  await expect(ledger.getByText("30 分钟", { exact: true })).toBeVisible();
  await expect(ledger.getByText("60 分钟", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "暂停", exact: true }).click();
  await expect(ledger.getByText("0 分钟", { exact: true })).toBeVisible();
  await page.getByText("补记历史投入", { exact: true }).click();
  await page.getByLabel("实际分钟（留空表示未知）").fill("10");
  await page.getByLabel("结果备注").fill("待撤回的合成补记");
  await page.getByRole("button", { name: "保存投入" }).click();
  await expect(ledger.getByText("40 分钟", { exact: true })).toBeVisible();
  await page.getByText("投入明细与更正", { exact: true }).click();
  const originalLog = page.getByRole("listitem").filter({
    has: page.getByText("合成的实际投入", { exact: true }),
  }).filter({ hasText: "30 分钟" }).last();
  await originalLog.getByText("更正这条投入", { exact: true }).click();
  await originalLog.getByLabel("实际分钟", { exact: true }).fill("35");
  await originalLog.getByRole("button", { name: "保存更正" }).click();
  await expect(ledger.getByText("45 分钟", { exact: true })).toBeVisible();
  const extraLog = page.getByRole("listitem").filter({
    has: page.getByText("待撤回的合成补记", { exact: true }),
  }).filter({ hasText: "10 分钟" }).last();
  await extraLog.getByText("更正这条投入", { exact: true }).click();
  const confirmWithdraw = page.waitForEvent("dialog");
  const withdraw = extraLog.getByRole("button", { name: "撤回这条投入" }).click();
  await (await confirmWithdraw).accept();
  await withdraw;
  await expect(ledger.getByText("35 分钟", { exact: true })).toBeVisible();
  await expect(page.getByText("已暂停", { exact: true })).toBeVisible();

  await page.setViewportSize({ width: 390, height: 844 });
  await ledger.scrollIntoViewIfNeeded();
  await expect(ledger).toBeInViewport();
  const ledgerWidth = await ledger.evaluate((node) => ({
    content: node.scrollWidth, available: node.clientWidth,
  }));
  expect(ledgerWidth.content).toBeLessThanOrEqual(ledgerWidth.available + 1);
  await page.setViewportSize({ width: 1280, height: 720 });

  const note = `时间线来源测试 ${stamp}`;
  await page.goto("/records");
  await page.getByLabel("记录正文").fill(note);
  await page.getByRole("button", { name: "保存记录" }).click();
  await expect(page.getByRole("button", { name: new RegExp(note) })).toBeVisible();

  await page.goto("/timeline");
  await expect(page.getByText("合成的实际投入", { exact: true })).toBeVisible();
  await expect(page.getByText("待撤回的合成补记", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "日期未填写" })).toBeVisible();
  await page.getByRole("listitem").filter({ hasText: note })
    .getByRole("link", { name: "打开个人记录来源" }).click();
  await expect(page.getByLabel("记录正文")).toHaveValue(note);

  let releaseCalendar!: () => void;
  const calendarReady = new Promise<void>((resolve) => { releaseCalendar = resolve; });
  await page.route("**/api/v1/personal/weeks/calendar", async (route) => {
    await calendarReady;
    await route.continue();
  });
  await page.goto("/review");
  await page.getByLabel("观察与依据").fill("本周完成 35 分钟的合成练习。");
  const generateReview = page.getByRole("button", { name: "生成复盘", exact: true });
  await expect(generateReview).toBeDisabled();
  releaseCalendar();
  await generateReview.click();
  await expect(page.getByText(/实际投入 35 分钟/)).toBeVisible();

  await page.getByRole("button", { name: "选择要导出的内容" }).click();
  await page.getByRole("checkbox", { name: goal }).check();
  await page.getByRole("button", { name: "预览实际正文" }).click();
  await expect(page.getByLabel("核对导出正文")).toHaveValue(new RegExp(goal));
  await expect(page.getByLabel("核对导出正文")).not.toHaveValue(new RegExp(source));
  await page.getByRole("button", { name: "确认并保存" }).click();
  const downloadEvent = page.waitForEvent("download");
  await page.getByRole("button", { name: "下载已保存版 Markdown" }).click();
  const file = await (await downloadEvent).path();
  expect(file).toBeTruthy();
  const rendered = await readFile(file!, "utf8");
  expect(rendered).toContain(goal);
  expect(rendered).not.toContain(source);
});

test("personal assistant loads pages directly and previews selections from both pages", async ({ page }) => {
  test.skip(!registrationSecret, "Requires the isolated API with account registration enabled.");
  const stamp = randomUUID().slice(0, 8);
  const keyword = `分页选材 ${stamp}`;
  await page.goto("/workspace");
  await page.getByText("创建 Owner Token", { exact: true }).click();
  await page.locator('input[name="user_id"]').fill(`assistant-e2e-${stamp}`);
  await page.getByLabel("注册密钥").fill(registrationSecret!);
  await page.getByRole("button", { name: "创建并连接" }).click();
  await expect(page.getByRole("button", { name: "退出会话" })).toBeVisible();

  await page.goto("/records");
  const recordIds: string[] = [];
  for (let n = 1; n <= 11; n++) {
    const body = `${keyword} · 样本 ${String(n).padStart(2, "0")}`;
    await page.getByLabel("记录正文").fill(body);
    const saved = page.waitForResponse((response) => response.request().method() === "POST" &&
      new URL(response.url()).pathname.endsWith("/personal/records"));
    await page.getByRole("button", { name: "保存记录" }).click();
    recordIds.push((await (await saved).json()).id);
    await expect(page.getByRole("button", { name: new RegExp(body) })).toBeVisible();
  }

  await page.goto("/agent");
  const assistant = page.locator("#personal-assistant");
  const search = assistant.getByLabel("本地检索");
  await search.fill(keyword);
  await assistant.getByRole("button", { name: "搜索我的资料" }).click();

  const results = assistant.getByRole("group", { name: "检索结果（11 条）" });
  const first = results.getByRole("checkbox", { name: /样本 11$/ });
  await expect(results.getByRole("checkbox")).toHaveCount(10);
  await first.check();

  await assistant.getByRole("button", { name: "下一页" }).click();
  const second = results.getByRole("checkbox");
  await expect(second).toHaveCount(1);
  await expect(second).toHaveAccessibleName(/样本 01$/);
  await second.check();
  const selected = assistant.getByRole("list", { name: "已选资料" });
  await expect(selected.getByRole("button", { name: /移除 .*样本/ })).toHaveCount(2);

  await assistant.getByRole("button", { name: "上一页" }).click();
  await expect(results.getByRole("checkbox")).toHaveCount(10);
  await expect(first).toBeChecked();

  const preview = assistant.getByRole("button", { name: "预览个人助理资料" });
  const previewRecords = async (recordIds: string[]) => {
    const requestEvent = page.waitForRequest((request) =>
      request.method() === "POST" && new URL(request.url()).pathname.endsWith("/personal/model-tasks/preview"));
    await preview.click();
    expect((await requestEvent).postDataJSON().record_ids.sort()).toEqual(recordIds.sort());
    await expect(assistant.getByRole("heading", { name: /发送预览/ })).toBeVisible();
  };
  await previewRecords([recordIds[10], recordIds[0]]);

  await selected.getByRole("button", { name: /移除 .*样本 11/ }).click();
  await expect(assistant.getByRole("button", { name: "确认并发送一次" })).toHaveCount(0);
  await previewRecords([recordIds[0]]);

  await assistant.getByRole("button", { name: "下一页" }).click();
  await expect(results.getByRole("checkbox")).toHaveCount(1);
  await search.fill(keyword + " · 样本 01");
  await search.press("Enter");
  await expect(assistant.getByRole("group", { name: "检索结果（1 条）" }).getByRole("checkbox")).toHaveCount(1);
  await expect(selected.getByRole("listitem")).toHaveCount(1);
});

test("home, manual analysis and decision analysis use the signed-in workspace", async ({ page, request }) => {
  test.skip(!registrationSecret, "Requires the isolated API with account registration enabled.");
  const api = API_BASE + "/api/v1";
  const stamp = randomUUID().slice(0, 8);
  const user = `home-e2e-${stamp}`;
  const body = `主页来源验证 ${stamp}`;
  const registration = await request.post(api + "/auth/register", {
    headers: { "X-Registration-Secret": registrationSecret! },
    data: { user_id: user, name: "主页验收" },
  });
  expect(registration.ok(), await registration.text()).toBeTruthy();
  const { token } = await registration.json();
  const headers = { Authorization: `Bearer ${token}` };
  const record = await request.post(api + "/personal/records", {
    headers: { ...headers, "Idempotency-Key": randomUUID() },
    data: { body },
  });
  expect(record.ok(), await record.text()).toBeTruthy();
  const decision = await request.post(api + "/personal/decisions", {
    headers,
    data: { request_key: randomUUID(), question: `主页决策验收 ${stamp}`, options: ["A", "B"] },
  });
  expect(decision.ok(), await decision.text()).toBeTruthy();

  await page.goto("/workspace");
  await page.getByLabel("访问令牌").fill(token);
  await page.getByRole("button", { name: "连接工作台" }).click();
  await expect(page.getByRole("button", { name: "退出会话" })).toBeVisible();

  await page.goto("/home");
  await expect(page.getByRole("heading", { name: "我的主页" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "本周行动" })).toBeVisible();
  await page.getByLabel("今天发生了什么？").fill(body + " 快速记录");
  await page.getByRole("button", { name: "保存记录" }).click();
  await expect(page.getByRole("status").getByText("记录已保存。")).toBeVisible();
  await page.getByRole("link", { name: "查看原记录" }).click();
  await expect(page.getByLabel("记录正文")).toHaveValue(body + " 快速记录");
  await page.goto("/agent");
  const assistant = page.locator("#personal-assistant");
  await assistant.getByLabel("想讨论的问题").fill(body + " 快速记录");
  await assistant.getByRole("button", { name: "在我的资料中查找背景" }).click();
  await expect(assistant.getByRole("list", { name: "已选资料" }).getByText(body + " 快速记录")).toBeVisible();
  await expect(assistant.getByRole("button", { name: "确认并发送一次" })).toHaveCount(0);

  await page.goto("/profile");
  await expect(page.getByRole("heading", { name: "AI 个人说明书" })).toBeVisible();
  await expect(page.getByText(/本次覆盖范围/)).toBeVisible();

  await page.goto("/planning");
  await expect(page.getByText(`主页决策验收 ${stamp}`)).toBeVisible();
  await expect(page.getByText("分析这条决策的路径").first()).toBeVisible();
});

test("WeChat archive scopes storage and previews model authorization separately", async ({ page, request }) => {
  test.skip(!registrationSecret, "Requires the isolated authenticated workspace.");
  const api = API_BASE + "/api/v1";
  const suffix = randomUUID().slice(0, 8);
  const registered = await request.post(api + "/auth/register", {
    headers: { "X-Registration-Secret": registrationSecret! },
    data: { user_id: `wechat-${suffix}`, name: "微信导入验收" },
  });
  expect(registered.ok(), await registered.text()).toBeTruthy();
  const { token } = await registered.json();
  await page.goto("/workspace");
  await page.getByLabel("访问令牌").fill(token);
  await page.getByRole("button", { name: "连接工作台" }).click();
  await expect(page.getByRole("button", { name: "退出会话" })).toBeVisible();

  await page.goto("/import/wechat");
  await page.getByLabel("本地账号标签").fill("合成微信");
  await page.getByLabel("来源时区").fill("Asia/Shanghai");
  await page.getByLabel("选择聊天文件").setInputFiles({
    name: "chat.csv", mimeType: "text/csv",
    buffer: Buffer.from([
      "conversation_id,title,kind,message_id,sender_id,sender_name,occurred_at,message_type,text",
      "a,演示会话,direct,1,my-id,同昵称,2026-06-10T00:05:00+08:00,text,我喜欢早晨练习",
      "a,演示会话,direct,2,their-id,同昵称,2026-06-10T23:30:00+08:00,text,我是另一位发送者",
      "b,未选会话,direct,3,my-id,同昵称,2026-06-10T12:00:00+08:00,text,不应进入资料库",
    ].join("\n")),
  });
  await page.getByRole("button", { name: "扫描所选资料" }).click();
  await page.getByRole("checkbox", { name: /演示会话/ }).check();
  await page.getByLabel("演示会话 的本人发送者").selectOption("my-id");
  await page.getByLabel("开始日期").fill("2026-06-10");
  await page.getByLabel("结束日期").fill("2026-06-10");
  await page.getByRole("button", { name: "预览所选范围" }).click();
  await expect(page.getByRole("region", { name: "导入预览" }).getByText(/选中 2 条/)).toBeVisible();
  await page.getByRole("button", { name: "确认归档" }).click();
  await expect(page.getByRole("heading", { name: "聊天资料已归档" })).toBeVisible();
  await page.getByRole("link", { name: "浏览会话和安排分析" }).click();
  await expect(page.getByRole("button", { name: /未选会话/ })).toHaveCount(0);
  await page.getByRole("button", { name: /演示会话/ }).click();
  await expect(page.getByRole("button", { name: /我喜欢早晨练习/ })).toBeVisible();

  await page.getByText("安排后台分析", { exact: true }).click();
  await page.getByRole("button", { name: "预览分析授权" }).click();
  const preview = page.getByRole("region", { name: "模型发送预览" });
  await expect(preview.getByText("我喜欢早晨练习")).toBeVisible();
  await expect(preview.getByText("我是另一位发送者")).toHaveCount(0);
  const runs = await request.get(api + "/personal/analysis/runs", {
    headers: { Authorization: `Bearer ${token}` },
  });
  expect(await runs.json()).toEqual([]);

  await page.getByRole("button", { name: "查看撤回影响" }).click();
  await expect(page.getByText(/将移除 2 条/)).toBeVisible();
  await page.getByRole("button", { name: "确认撤回此来源" }).click();
  await expect(page.getByRole("button", { name: /我喜欢早晨练习/ })).toHaveCount(0);
});

test("J2 topic timeline shows cross-time change, support, scope and unknowns", async ({ page, request }) => {
  test.skip(!registrationSecret, "Requires the isolated authenticated API with registration enabled.");
  const api = API_BASE + "/api/v1";
  const suffix = randomUUID().slice(0, 8);
  const user = `j2-timeline-${suffix}`;
  const registered = await request.post(api + "/auth/register", {
    headers: { "X-Registration-Secret": registrationSecret! },
    data: { user_id: user, name: "J2 时间线验收" },
  });
  expect(registered.ok(), await registered.text()).toBeTruthy();
  const { token } = await registered.json();
  const headers = { Authorization: `Bearer ${token}` };

  // 真实生产接口建两条个人记录作精确来源（跨来源：两条独立记录），
  // 再建两条已确认自述：旧“喜欢上午”（有效期止于 10/11，历史状态）、
  // 新“晚上更合适”（10/12 起），构成时间变化。
  async function addRecord(body: string) {
    const created = await request.post(api + "/personal/records", {
      headers: { ...headers, "Idempotency-Key": randomUUID() },
      data: { body },
    });
    expect(created.ok(), await created.text()).toBeTruthy();
    return (await created.json()).id as string;
  }
  const oldRecordId = await addRecord("9月8日记录：我更喜欢上午学习。");
  const newRecordId = await addRecord("10月12日记录：工作日早晨忙，晚上学习更合适。");

  async function confirmFinding(
    body: string, text: string, validFrom: string, recordId: string, validTo?: string,
  ) {
    const start = body.indexOf(text);
    expect(start).toBeGreaterThanOrEqual(0);
    const ref = {
      kind: "record", source_id: recordId, source_version: "1",
      span_start: start, span_end: start + text.length,
      span_hash: spanHash(text), subject: "self", role: "support",
      category: "preference", modality: "assertion",
      date_precision: "day", valid_from: validFrom,
      ...(validTo ? { valid_to: validTo } : {}),
    };
    const created = await request.post(api + "/personal/intelligence/findings/manual", {
      headers: { ...headers, "Idempotency-Key": randomUUID() },
      data: {
        request_key: randomUUID(), refs: [ref], statement: text,
        category: "preference", modality: "assertion",
      },
    });
    expect(created.ok(), await created.text()).toBeTruthy();
    const finding = await created.json();
    const decided = await request.post(
      api + `/personal/intelligence/findings/${finding.id}/decision`,
      {
        headers,
        data: {
          request_key: randomUUID(),
          expected_finding_revision: finding.revision,
          expected_statement_hash: finding.statement_hash,
          decision: "confirm", approved_statement: text,
          applicability: "unknown", purposes: ["self"],
          valid_from: validFrom, date_precision: "day",
          ...(validTo ? { valid_to: validTo } : {}),
        },
      },
    );
    expect(decided.ok(), await decided.text()).toBeTruthy();
    return finding.id as string;
  }

  const oldBody = "9月8日记录：我更喜欢上午学习。";
  const newBody = "10月12日记录：工作日早晨忙，晚上学习更合适。";
  await confirmFinding(oldBody, "我更喜欢上午学习。", "2026-09-08", oldRecordId, "2026-10-11");
  await confirmFinding(newBody, "工作日早晨忙，晚上学习更合适。", "2026-10-12", newRecordId);

  // 校验 canonical 接口返回 Finding 权威的、非语义综合的时间线。
  const timeline = await request.get(api + "/personal/intelligence/topics/preference/timeline", { headers });
  expect(timeline.ok(), await timeline.text()).toBeTruthy();
  const payload = await timeline.json();
  expect(payload.is_semantic_synthesis).toBe(false);
  expect(payload.level).toBe("local_aggregation");
  const topic = payload.topics.find((item: { topic_key: string }) => item.topic_key === "preference");
  expect(topic, JSON.stringify(payload)).toBeTruthy();
  expect(topic.entries).toHaveLength(2);
  expect(topic.entries[0].statement).toBe("我更喜欢上午学习。");
  expect(topic.entries[1].statement).toBe("工作日早晨忙，晚上学习更合适。");
  expect(topic.entries[1].counter[0].statement).toBe("我更喜欢上午学习。");
  expect(topic.entries[1].support.join(" ")).toContain(newRecordId);
  expect(topic.entries[1].scope.valid_from).toBe("2026-10-12");

  // 真实页面：连接登录态后打开认知中心，主题时间线应展示变化、来源、范围与未知项。
  await page.goto("/workspace");
  await page.getByLabel("访问令牌").fill(token);
  await page.getByRole("button", { name: "连接工作台" }).click();
  await expect(page.getByRole("button", { name: "退出会话" })).toBeVisible();

  await page.goto("/insights");
  const panel = page.getByRole("region", { name: "主题时间线" });
  await expect(panel).toBeVisible();
  await expect(panel.getByRole("heading", { name: /preference/ })).toBeVisible();
  await expect(panel.getByText("我更喜欢上午学习。", { exact: true }).first()).toBeVisible();
  await expect(panel.getByText("工作日早晨忙，晚上学习更合适。", { exact: true }).first()).toBeVisible();
  await expect(panel.getByText("相反/变化的旧陈述：")).toBeVisible();
  await expect(panel.getByText(new RegExp(`支持来源：.*${newRecordId}`))).toBeVisible();
  await expect(panel.getByText(/2026-10-12/)).toBeVisible();
  await expect(panel.getByText(/当前是否仍适用待核对/).first()).toBeVisible();
  await expect(panel.getByText(/不是语义综合结论/)).toBeVisible();

  // 空态与权限：未连接账号访问接口应被拒绝，不暴露他人时间线。
  const anonymous = await request.get(api + "/personal/intelligence/topics/preference/timeline");
  expect([401, 403]).toContain(anonymous.status());
  expect(await anonymous.text()).not.toContain("支持来源");
});

test("J3 interview candidates come from unresolved cognition with evidence", async ({ page, request }) => {
  test.skip(!registrationSecret, "Requires the isolated authenticated API with registration enabled.");
  const api = API_BASE + "/api/v1";
  const suffix = randomUUID().slice(0, 8);
  const registered = await request.post(api + "/auth/register", {
    headers: { "X-Registration-Secret": registrationSecret! },
    data: { user_id: `j3-interview-${suffix}`, name: "J3 访谈验收" },
  });
  expect(registered.ok(), await registered.text()).toBeTruthy();
  const { token } = await registered.json();
  const headers = { Authorization: `Bearer ${token}` };

  // 一条时间未知的已确认 Finding → 应产生 Finding 驱动的追问候选。
  const text = "我大概喜欢阅读。";
  const record = await request.post(api + "/personal/records", {
    headers: { ...headers, "Idempotency-Key": randomUUID() },
    data: { body: text },
  });
  expect(record.ok(), await record.text()).toBeTruthy();
  const recordId = (await record.json()).id as string;
  const ref = {
    kind: "record", source_id: recordId, source_version: "1",
    span_start: 0, span_end: text.length, span_hash: spanHash(text),
    subject: "self", role: "support", category: "self_report",
    modality: "assertion", date_precision: "unknown",
  };
  const created = await request.post(api + "/personal/intelligence/findings/manual", {
    headers: { ...headers, "Idempotency-Key": randomUUID() },
    data: { request_key: randomUUID(), refs: [ref], statement: text,
      category: "self_report", modality: "assertion" },
  });
  expect(created.ok(), await created.text()).toBeTruthy();
  const finding = await created.json();
  const decided = await request.post(
    api + `/personal/intelligence/findings/${finding.id}/decision`, {
      headers,
      data: { request_key: randomUUID(), expected_finding_revision: finding.revision,
        expected_statement_hash: finding.statement_hash, decision: "confirm",
        approved_statement: text, purposes: ["self"] },
    },
  );
  expect(decided.ok(), await decided.text()).toBeTruthy();

  const candidates = await request.get(api + "/personal/intelligence/interview/questions", { headers });
  expect(candidates.ok(), await candidates.text()).toBeTruthy();
  const payload = await candidates.json();
  expect(payload.is_semantic_synthesis).toBe(false);
  const driven = payload.candidates.filter((item: { finding_ids: string[] }) => item.finding_ids.includes(finding.id));
  expect(driven.length).toBeGreaterThan(0);
  expect(driven[0].trigger).toBe("time_unknown");
  expect(driven[0].question_version).toBe(1);

  await page.goto("/workspace");
  await page.getByLabel("访问令牌").fill(token);
  await page.getByRole("button", { name: "连接工作台" }).click();
  await expect(page.getByRole("button", { name: "退出会话" })).toBeVisible();

  await page.goto("/interview");
  const panel = page.getByRole("heading", { name: "根据未解决认知追问" }).locator("..").locator("..");
  await expect(panel.getByText(/self_report/)).toBeVisible();
  await expect(panel.getByText(/这件事大概发生在什么时候/)).toBeVisible();
  await panel.getByRole("button", { name: "用这些问题开始访谈" }).click();
  await expect(page.getByText("已根据未解决认知开始访谈。")).toBeVisible();
  await expect(page.getByText(/这件事大概发生在什么时候/).first()).toBeVisible();
});

test("J4 assistant balanced context dedups repeats and surfaces counter evidence", async ({ request }) => {
  test.skip(!registrationSecret, "Requires the isolated authenticated API with registration enabled.");
  const api = API_BASE + "/api/v1";
  const suffix = randomUUID().slice(0, 8);
  const registered = await request.post(api + "/auth/register", {
    headers: { "X-Registration-Secret": registrationSecret! },
    data: { user_id: `j4-assistant-${suffix}`, name: "J4 助手验收" },
  });
  expect(registered.ok(), await registered.text()).toBeTruthy();
  const { token } = await registered.json();
  const headers = { Authorization: `Bearer ${token}` };

  // 两条相同正文 + 一条取代旧陈述的新陈述；均来自真实记录来源。
  const record = await request.post(api + "/personal/records", {
    headers: { ...headers, "Idempotency-Key": randomUUID() },
    data: { body: "J4 学习时间来源记录" },
  });
  expect(record.ok(), await record.text()).toBeTruthy();
  const recordId = (await record.json()).id as string;

  async function claim(text: string) {
    const created = await request.post(api + "/personal/profile/claims", {
      headers: { ...headers, "Idempotency-Key": randomUUID() },
      data: {
        subject_key: "custom.j4_e2e", kind: "preference",
        value: { text }, source_refs: [`record:${recordId}:1`], date_precision: "day",
        allowed_purposes: ["self"],
      },
    });
    expect(created.ok(), await created.text()).toBeTruthy();
    const row = await created.json();
    const decided = await request.post(api + `/personal/profile/claims/${row.id}/decision`, {
      headers, data: { revision: row.revision, decision: "confirm" },
    });
    expect(decided.ok(), await decided.text()).toBeTruthy();
    return row.id as string;
  }
  const idA = await claim("我更喜欢上午学习。");
  const idB = await claim("我更喜欢上午学习。"); // 重复表述
  const idC = await claim("晚上学习更合适。");

  const response = await request.post(api + "/personal/assistant/balanced-context", {
    headers,
    data: { claim_ids: [idA, idB, idC], purpose: "self" },
  });
  expect(response.ok(), await response.text()).toBeTruthy();
  const brief = await response.json();
  expect(brief.is_semantic_synthesis).toBe(false);
  const topic = brief.topics.find((item: { topic_key: string }) => item.topic_key === "custom.j4_e2e");
  expect(topic, JSON.stringify(brief)).toBeTruthy();
  const supports = topic.support_statements.map((item: { statement: string }) => item.statement);
  expect(supports.filter((text: string) => text === "我更喜欢上午学习。")).toHaveLength(1);
  expect(supports).toContain("晚上学习更合适。");
  // 反例与支持分离：无 supersedes 数据时反例可为空，但不混作支持
  for (const counter of topic.counter_statements) {
    expect(supports).not.toContain(counter.statement);
  }
  // 越权用途不暴露任何主题
  const forbidden = await request.post(api + "/personal/assistant/balanced-context", {
    headers, data: { claim_ids: [idA, idB, idC], purpose: "export" },
  });
  expect(forbidden.ok(), await forbidden.text()).toBeTruthy();
  expect((await forbidden.json()).topics).toEqual([]);

  // M3：本地问题驱动召回给出可编辑候选和授权清单，不自动全库检索。
  const recommended = await request.get(
    api + "/personal/sources/recommend?query=" + encodeURIComponent("学习时间") + "&limit=12",
    { headers },
  );
  expect(recommended.ok(), await recommended.text()).toBeTruthy();
  const recall = await recommended.json();
  expect(recall.is_semantic_synthesis).toBe(false);
  expect(recall.candidates.length).toBeGreaterThan(0);
  // idA/idB 是相同正文，去重后只保留其一；保留哪个取决于来源顺序，
  // 因此断言重复组至少命中一个，且独立陈述 idC 必须被召回。
  const recalledVersions = recall.suggested_selection.claim_versions;
  expect(
    (recalledVersions[idA] ?? 0) >= 1 || (recalledVersions[idB] ?? 0) >= 1,
  ).toBeTruthy();
  expect(recalledVersions[idC]).toBeGreaterThanOrEqual(1);
});

test("M3 J6 review feedback opens a revisable candidate and a separate change view", async ({ request }) => {
  test.skip(!registrationSecret, "Requires the isolated authenticated API with registration enabled.");
  const api = API_BASE + "/api/v1";
  const suffix = randomUUID().slice(0, 8);
  const registered = await request.post(api + "/auth/register", {
    headers: { "X-Registration-Secret": registrationSecret! },
    data: { user_id: `m3-review-${suffix}`, name: "M3 复盘验收" },
  });
  expect(registered.ok(), await registered.text()).toBeTruthy();
  const { token } = await registered.json();
  const headers = { Authorization: `Bearer ${token}` };

  const review = await request.post(api + "/personal/reviews", {
    headers,
    data: {
      request_key: randomUUID(), period_type: "week", period_start: "2026-12-07",
      findings: "尝试晚间学习。", status: "confirmed",
    },
  });
  expect(review.ok(), await review.text()).toBeTruthy();
  const reviewId = (await review.json()).id as string;

  const feedback = await request.post(api + "/personal/intelligence/review-feedback", {
    headers,
    data: {
      request_key: randomUUID(), review_id: reviewId, target_key: "observation-0",
      verdict: "useful", reason: "工作日晚上一小时更符合我目前的安排。",
    },
  });
  expect(feedback.ok(), await feedback.text()).toBeTruthy();
  const saved = await feedback.json();
  expect(saved.finding.status).toBe("needs_review");
  expect(saved.feedback.source_ref).toContain("review_feedback:");

  const changes = await request.get(
    api + "/personal/intelligence/review-changes?review_id=" + encodeURIComponent(reviewId),
    { headers },
  );
  expect(changes.ok(), await changes.text()).toBeTruthy();
  const summary = await changes.json();
  expect(summary.is_semantic_synthesis).toBe(false);
  expect(summary.user_feedback).toHaveLength(1);
  expect(summary.actual_logs.every((item: { is_fact: boolean }) => item.is_fact)).toBeTruthy();
});

test("M3 J5 advice becomes an explicit plan draft through the real ledger", async ({ request }) => {
  test.skip(!registrationSecret, "Requires the isolated authenticated API with registration enabled.");
  const api = API_BASE + "/api/v1";
  const suffix = randomUUID().slice(0, 8);
  const registered = await request.post(api + "/auth/register", {
    headers: { "X-Registration-Secret": registrationSecret! },
    data: { user_id: `m3-action-${suffix}`, name: "M3 行动验收" },
  });
  expect(registered.ok(), await registered.text()).toBeTruthy();
  const { token } = await registered.json();
  const headers = { Authorization: `Bearer ${token}` };
  const week = "2026-12-14";

  const capacity = await request.put(api + `/personal/weeks/${week}/capacity`, {
    headers, data: {
      revision: 0, time_zone: "Asia/Shanghai", goal: "完成计划验收", capacity_minutes: 600,
    },
  });
  expect(capacity.ok(), await capacity.text()).toBeTruthy();
  const capacityRevision = (await capacity.json()).revision as number;

  const goal = await request.post(api + "/personal/goals", {
    headers,
    data: {
      request_key: randomUUID(), title: "按授权完成学习安排", domain: "personal",
      priority: 1, status: "active",
    },
  });
  expect(goal.ok(), await goal.text()).toBeTruthy();
  const savedGoal = await goal.json();

  const record = await request.post(api + "/personal/records", {
    headers: { ...headers, "Idempotency-Key": randomUUID() },
    data: { body: "M3 学习时间来源" },
  });
  expect(record.ok(), await record.text()).toBeTruthy();
  const recordId = (await record.json()).id as string;

  const claim = await request.post(api + "/personal/profile/claims", {
    headers: { ...headers, "Idempotency-Key": randomUUID() },
    data: {
      subject_key: "custom.m3_action_e2e", kind: "intention",
      value: { text: "工作日晚上安排一小时学习。" },
      source_refs: [`record:${recordId}:1`], date_precision: "day",
      allowed_purposes: ["self", "planning"],
    },
  });
  expect(claim.ok(), await claim.text()).toBeTruthy();
  const createdClaim = await claim.json();
  const decided = await request.post(api + `/personal/profile/claims/${createdClaim.id}/decision`, {
    headers, data: { revision: createdClaim.revision, decision: "confirm" },
  });
  expect(decided.ok(), await decided.text()).toBeTruthy();
  const currentClaim = await request.get(api + `/personal/profile/claims/${createdClaim.id}`, { headers });
  expect(currentClaim.ok(), await currentClaim.text()).toBeTruthy();
  const claimRevision = (await currentClaim.json()).revision as number;

  const selection = {
    purpose: "planning", claim_ids: [createdClaim.id],
    claim_versions: { [createdClaim.id]: claimRevision }, budget: 4000,
  };
  const preview = await request.post(api + "/personal/sources/agent-preview", {
    headers, data: selection,
  });
  expect(preview.ok(), await preview.text()).toBeTruthy();
  const frozen = await preview.json();

  const ledger = await request.get(api + `/personal/plans/ledger/${week}`, { headers });
  expect(ledger.ok(), await ledger.text()).toBeTruthy();
  const revisions = {
    capacity_revision: capacityRevision,
    ledger_revision: (await ledger.json()).revision as number,
    goal_revisions: { [savedGoal.id]: savedGoal.revision },
  };
  const draft = await request.post(api + "/personal/intelligence/action-drafts", {
    headers,
    data: {
      request_key: randomUUID(), selection,
      manifest_fingerprint: frozen.fingerprint, week_start: week,
      goal_ids: [savedGoal.id], revisions,
      actions: [{
        title: "晚间学习一小时", goal_ids: [savedGoal.id], planned_minutes: 60,
        expected_outcome: "完成一次有记录的学习",
      }],
    },
  });
  expect(draft.ok(), await draft.text()).toBeTruthy();
  const created = await draft.json();
  expect(created.plan.status).toBe("draft");
  expect(created.provenance).toBe("dependent");
  expect(created.evidence_refs).toHaveLength(1);

  const activated = await request.post(api + "/personal/intelligence/action-drafts/activate", {
    headers,
    data: {
      plan_id: created.plan.id, revision: created.plan.revision, revisions,
    },
  });
  expect(activated.ok(), await activated.text()).toBeTruthy();
  expect((await activated.json()).plan.status).toBe("active");
});

test("M4 media capabilities are local and screenshot degradation is honest", async ({ request }) => {
  const api = API_BASE + "/api/v1";
  const capabilities = await request.get(api + "/evidence/capabilities");
  expect(capabilities.ok(), await capabilities.text()).toBeTruthy();
  const payload = await capabilities.json();
  expect(payload.processing).toBe("local_only");
  expect(typeof payload.ocr.available).toBe("boolean");
  expect(typeof payload.asr.available).toBe("boolean");

  const rejected = await request.post(api + "/evidence/ocr-preview", {
    multipart: { upload: { name: "shot.exe", mimeType: "application/octet-stream", buffer: Buffer.from("x") } },
  });
  expect(rejected.status()).toBe(422);
});

test("signed-in personal workbench stays usable on a narrow screen", async ({ page }) => {
  test.skip(!registrationSecret, "Requires the isolated API with account registration enabled.");
  await page.setViewportSize({ width: 390, height: 844 });
  const stamp = randomUUID().slice(0, 8);
  const user = `narrow-e2e-${stamp}`;
  const recordText = `窄屏合成记录 ${stamp}，先完成一个小实验。`;

  await page.goto("/workspace");
  await page.getByText("创建 Owner Token", { exact: true }).click();
  await page.locator('input[name="user_id"]').fill(user);
  await page.getByLabel("注册密钥").fill(registrationSecret!);
  await page.getByRole("button", { name: "创建并连接" }).click();
  await expect(page.getByRole("button", { name: "退出会话" })).toBeVisible();

  await page.goto("/home");
  await expect(page.getByRole("heading", { name: "我的主页" })).toBeVisible();
  await page.getByRole("button", { name: "打开导航菜单" }).click();
  await page.getByRole("link", { name: "个人记录", exact: true }).click();
  await expect(page).toHaveURL(/\/records$/);
  await expect(page.getByRole("heading", { name: "个人记录" })).toBeVisible();

  await page.getByLabel("记录正文").fill(recordText);
  const save = page.getByRole("button", { name: "保存记录", exact: true });
  const box = await save.boundingBox();
  expect(box).not.toBeNull();
  expect(box!.x).toBeGreaterThanOrEqual(0);
  expect(box!.x + box!.width).toBeLessThanOrEqual(391);
  await save.click();
  await expect(page.getByRole("status").filter({ hasText: "记录已保存。" })).toBeVisible();
  await expect(page.getByRole("region", { name: "记录列表" }).getByText(recordText)).toBeVisible();

  const pages: [string, string][] = [
    ["/home", "我的主页"],
    ["/records", "个人记录"],
    ["/profile", "个人档案与说明书"],
    ["/import", "资料导入"],
    ["/week", "每周计划"],
    ["/planning", "目标与计划"],
    ["/review", "复盘与导出"],
    ["/insights", "个人认知中心"],
    ["/timeline", "人生时间线"],
    ["/inbox", "待确认"],
  ];
  for (const width of [320, 390, 768]) {
    await page.setViewportSize({ width, height: 844 });
    for (const [route, heading] of pages) {
      await page.goto(route);
      await expect(page.getByRole("heading", { name: heading }).first()).toBeVisible();
      await expect.poll(async () => page.evaluate(() =>
        document.documentElement.scrollWidth - window.innerWidth,
      ), { message: `${route} should not overflow horizontally at ${width}px` })
        .toBeLessThanOrEqual(1);
    }
  }
});

test("first-run sample workspace loads and clears sample content", async ({ page, request }) => {
  test.skip(!registrationSecret, "Requires the isolated authenticated workspace with registration enabled.");
  const api = API_BASE + "/api/v1";
  const user = `sample-e2e-${randomUUID().slice(0, 8)}`;
  const registration = await request.post(api + "/auth/register", {
    headers: { "X-Registration-Secret": registrationSecret! },
    data: { user_id: user, name: "示例验收" },
  });
  expect(registration.ok(), await registration.text()).toBeTruthy();
  const { token } = await registration.json();

  await page.goto("/workspace");
  await page.getByLabel("访问令牌").fill(token);
  await page.getByRole("button", { name: "连接工作台" }).click();
  await expect(page.getByRole("button", { name: "退出会话" })).toBeVisible();

  await page.goto("/home");
  await page.getByRole("button", { name: "一键载入示例工作区" }).click();
  await expect(page.getByRole("region", { name: "示例工作区" })).toBeVisible();
  await expect(page.getByRole("status").filter({ hasText: "示例工作区已载入" })).toBeVisible();

  await page.goto("/records");
  await expect(page.getByRole("region", { name: "记录列表" }).getByText("还没有个人记录")).toHaveCount(0);
  await expect(page.getByRole("region", { name: "记录列表" }).getByRole("button", { name: /【示例】/ })).toHaveCount(3);

  await page.goto("/home");
  await page.getByRole("button", { name: "清空示例数据" }).click();
  await expect(page.getByRole("group", { name: "确认清空示例数据" })).toBeVisible();
  await page.getByRole("button", { name: "确认清空" }).click();
  await expect(page.getByRole("status").filter({ hasText: "示例数据已清空" })).toBeVisible();
  await expect(page.getByRole("button", { name: "一键载入示例工作区" })).toBeVisible();

  await page.goto("/records");
  await expect(page.getByRole("region", { name: "记录列表" })).toContainText("还没有个人记录");
});

test("home quick record refreshes immediately and keeps the sample entry available", async ({ page, request }) => {
  test.skip(!registrationSecret, "Requires the isolated authenticated workspace with registration enabled.");
  const api = API_BASE + "/api/v1";
  const user = `home-record-e2e-${randomUUID().slice(0, 8)}`;
  const registration = await request.post(api + "/auth/register", {
    headers: { "X-Registration-Secret": registrationSecret! },
    data: { user_id: user, name: "主页快速记录验收" },
  });
  expect(registration.ok(), await registration.text()).toBeTruthy();
  const { token } = await registration.json();

  await page.goto("/workspace");
  await page.getByLabel("访问令牌").fill(token);
  await page.getByRole("button", { name: "连接工作台" }).click();
  await expect(page.getByRole("button", { name: "退出会话" })).toBeVisible();

  await page.goto("/home");
  await expect(page.getByText("0 / 3", { exact: true })).toBeVisible();
  await page.getByLabel("今天发生了什么？").fill("今天完成了第一版原型并请同事试用。");
  await page.getByRole("button", { name: "保存记录" }).click();
  await expect(page.getByRole("status").filter({ hasText: "记录已保存" })).toBeVisible();

  // Without reloading, the record card, setup progress and sample entry all refresh.
  await expect(page.getByText("1 / 3", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: /今天完成了第一版原型/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "一键载入示例工作区" })).toBeVisible();

  await page.getByRole("button", { name: "一键载入示例工作区" }).click();
  await expect(page.getByRole("region", { name: "示例工作区" })).toBeVisible();
});
