import { randomUUID } from "node:crypto";
import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";

const registrationSecret = process.env.E2E_PERSONAL_REGISTRATION_SECRET;

test("calendar preference survives reload and determines future planning windows", async ({ page }) => {
  test.skip(!registrationSecret, "Requires the isolated API with account registration enabled.");
  await page.goto("/workspace");
  await page.getByText("创建 Owner Token", { exact: true }).click();
  await page.getByLabel("账号标识").fill(`calendar-e2e-${randomUUID().slice(0, 8)}`);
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
  await page.getByLabel("周可用分钟").fill("120");
  await page.getByLabel("本周目标", { exact: true }).fill("新周历容量");
  await page.getByRole("button", { name: "保存容量和目标" }).click();
  await expect(page.getByText("已保存本周容量和目标。")).toBeVisible();
  await page.goto(`/planning?week=${start}`);
  await expect(page.getByRole("region", { name: "本周资源账本" }).getByText("120 分钟").first())
    .toBeVisible();
});

test("interview preserves other drafts, allows skipped answers and removes private content", async ({ page }) => {
  test.skip(!registrationSecret, "Requires the isolated API with account registration enabled.");
  await page.goto("/workspace");
  await page.getByText("创建 Owner Token", { exact: true }).click();
  await page.getByLabel("账号标识").fill(`interview-e2e-${randomUUID().slice(0, 8)}`);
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
  await page.getByLabel("账号标识").fill(user);
  await page.getByLabel("注册密钥").fill(registrationSecret!);
  await page.getByRole("button", { name: "创建并连接" }).click();
  await expect(page.getByRole("button", { name: "退出会话" })).toBeVisible();

  await page.goto("/import");
  await page.getByLabel("文件名").fill("synthetic.md");
  await page.getByLabel("文件内容").fill(source);
  await page.getByRole("button", { name: "预览", exact: true }).click();
  await expect(page.getByRole("heading", { name: "预览：synthetic.md" })).toBeVisible();
  await expect(page.getByRole("paragraph").filter({ hasText: source })).toBeVisible();
  await page.getByRole("button", { name: "保存并生成候选" }).click();
  await expect(page.getByRole("status").filter({ hasText: "生成 1 条候选" })).toBeVisible();

  await page.goto("/profile");
  await expect(page.getByText(source, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "确认", exact: true }).click();
  await expect(page.getByText("已确认陈述。")).toBeVisible();

  await page.goto("/week");
  await page.getByLabel("周可用分钟").fill("180");
  await page.getByLabel("本周目标", { exact: true }).fill("合成周目标");
  await page.getByRole("button", { name: "保存容量和目标" }).click();
  await expect(page.getByText("已保存本周容量和目标。")).toBeVisible();

  await page.goto("/planning");
  const ledger = page.getByRole("region", { name: "本周资源账本" });
  await expect(ledger.getByText("180 分钟").first()).toBeVisible();
  await page.getByLabel("目标名称").fill(goal);
  await page.getByRole("button", { name: "保存目标", exact: true }).click();
  const goalChoice = page.getByRole("checkbox", { name: goal });
  await expect(goalChoice).toBeVisible();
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
  await page.getByRole("button", { name: "校验并保存草稿" }).click();
  await page.getByRole("button", { name: "激活", exact: true }).click();
  await expect(ledger.getByText("90 分钟").first()).toBeVisible();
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

  await page.goto("/review");
  await page.getByLabel("观察与依据").fill("本周完成 35 分钟的合成练习。");
  await page.getByRole("button", { name: "生成复盘", exact: true }).click();
  await expect(page.getByText(/已知投入 35 分钟/)).toBeVisible();

  await page.getByRole("button", { name: "选择上下文包内容" }).click();
  await page.getByRole("checkbox", { name: goal }).check();
  await page.getByRole("button", { name: "预览实际正文" }).click();
  await expect(page.getByLabel("核对上下文包正文")).toHaveValue(new RegExp(goal));
  await expect(page.getByLabel("核对上下文包正文")).not.toHaveValue(new RegExp(source));
  await page.getByRole("button", { name: "确认并保存" }).click();
  const downloadEvent = page.waitForEvent("download");
  await page.getByRole("button", { name: "下载 Markdown" }).click();
  const file = await (await downloadEvent).path();
  expect(file).toBeTruthy();
  const rendered = await readFile(file!, "utf8");
  expect(rendered).toContain(goal);
  expect(rendered).not.toContain(source);
});

test("personal assistant loads pages directly and previews selections from both pages", async ({ page }) => {
  test.skip(!registrationSecret, "Requires the isolated API with account registration enabled.");
  const stamp = randomUUID().slice(0, 8);
  const keyword = '分页选材 ' + stamp;
  await page.goto("/workspace");
  await page.getByText("创建 Owner Token", { exact: true }).click();
  await page.getByLabel("账号标识").fill('assistant-e2e-' + stamp);
  await page.getByLabel("注册密钥").fill(registrationSecret!);
  await page.getByRole("button", { name: "创建并连接" }).click();
  await expect(page.getByRole("button", { name: "退出会话" })).toBeVisible();

  await page.goto("/records");
  for (let n = 1; n <= 11; n++) {
    const body = keyword + " · 样本 " + String(n).padStart(2, "0");
    await page.getByLabel("记录正文").fill(body);
    await page.getByRole("button", { name: "保存记录" }).click();
    await expect(page.getByRole("button", { name: new RegExp(body) })).toBeVisible();
  }

  await page.goto("/agent");
  const assistant = page.locator("#personal-assistant");
  await assistant.getByText("个人助手", { exact: true }).click();
  const search = assistant.getByLabel("本地检索");
  await search.fill(keyword);
  await assistant.getByRole("button", { name: "搜索我的资料" }).click();

  const results = assistant.getByRole("group", { name: "检索结果（11）" });
  const first = results.getByRole("checkbox").first();
  await expect(results.getByRole("checkbox")).toHaveCount(10);
  const firstId = await first.getAttribute("id");
  expect(firstId).toMatch(/^source-record-/);
  await first.check();

  await assistant.getByRole("button", { name: "下一页" }).click();
  const second = results.getByRole("checkbox");
  await expect(second).toHaveCount(1);
  const secondId = await second.getAttribute("id");
  expect(secondId).toMatch(/^source-record-/);
  expect(secondId).not.toBe(firstId);
  await second.check();
  await expect(assistant.getByRole("group", { name: "已选资料（2）" })
    .getByRole("button", { name: /移除已选记录.*样本/ })).toHaveCount(2);

  await assistant.getByRole("button", { name: "上一页" }).click();
  await expect(results.getByRole("checkbox")).toHaveCount(10);
  await expect(first).toHaveAttribute("id", firstId!);
  await expect(first).toBeChecked();

  const preview = assistant.getByRole("button", { name: "预览个人助理资料" });
  const previewRecords = async (recordIds: string[]) => {
    await assistant.getByRole("button", { name: "确认资料选择" }).click();
    const requestEvent = page.waitForRequest((request) =>
      request.method() === "POST" && new URL(request.url()).pathname.endsWith("/personal/model-tasks/preview"));
    await preview.click();
    expect((await requestEvent).postDataJSON().record_ids.sort()).toEqual(recordIds.sort());
    await expect(assistant.getByRole("heading", { name: /发送预览/ })).toBeVisible();
  };
  const recordId = (id: string) => id.replace(/^source-record-/, "");
  await previewRecords([recordId(firstId!), recordId(secondId!)]);

  const selected = assistant.getByRole("group", { name: "已选资料（2）" });
  await selected.getByRole("button", { name: /移除已选记录/ }).first().click();
  await expect(assistant.getByRole("button", { name: "确认并发送一次" })).toHaveCount(0);
  await previewRecords([recordId(secondId!)]);

  await assistant.getByRole("button", { name: "下一页" }).click();
  await expect(results.getByRole("checkbox")).toHaveCount(1);
  await search.fill(keyword + " · 样本 01");
  await search.press("Enter");
  await expect(assistant.getByRole("group", { name: "检索结果（1）" }).getByRole("checkbox")).toHaveCount(1);
  await expect(assistant.getByRole("group", { name: "已选资料（1）" })).toBeVisible();
});
