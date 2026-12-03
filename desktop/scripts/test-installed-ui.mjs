import { chromium, expect } from "../../frontend/node_modules/@playwright/test/index.mjs";
import { readFile } from "node:fs/promises";

const port = Number(process.argv[2]);
if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error("Missing WebView test port");
const endpoint = "http://127.0.0.1:" + port;
let ready = false;
const deadline = Date.now() + 45_000;
while (!ready && Date.now() < deadline) {
  const response = await fetch(endpoint + "/json/version", { signal: AbortSignal.timeout(1500) })
    .catch(() => null);
  ready = Boolean(response?.ok);
  if (!ready) await new Promise((resolve) => setTimeout(resolve, 400));
}
if (!ready) throw new Error("Installed WebView did not open its loopback automation port");
const browser = await chromium.connectOverCDP(endpoint, { timeout: 15_000 });
try {
  const [page] = browser.contexts().flatMap((context) => context.pages());
  if (!page) throw new Error("Desktop WebView is missing");
  const url = new URL(page.url());
  if (url.hostname !== "tauri.localhost") throw new Error("Expected the bundled frontend origin");
  await page.goto(new URL("/settings/", url).href);
  await expect(page.getByRole("heading", { name: "桌面设置" })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByRole("combobox", { name: "模型来源" })).toHaveValue("demo", { timeout: 15_000 });
  await page.goto(new URL("/agent/", url).href);
  await expect(page.getByRole("button", { name: "新建会话" })).toBeEnabled({ timeout: 15_000 });
  await page.getByRole("textbox", { name: "会话标题" }).fill("Installed UI");
  await page.getByRole("button", { name: "新建会话" }).click();
  await expect(page.getByRole("button", { name: "Installed UI" })).toBeVisible({ timeout: 10_000 });
  await page.goto(new URL("/records/", url).href);
  await page.getByRole("textbox", { name: "记录正文" }).fill("Windows 安装验收的合成记录");
  await page.getByRole("button", { name: "保存记录" }).click();
  await expect(page.getByRole("button", { name: /Windows 安装验收的合成记录/ })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("button", { name: /Windows 安装验收的合成记录/ })).toBeVisible();

  let remoteRequests = 0;
  await page.route("https://installed-smoke.invalid/**", async (route) => {
    remoteRequests += 1;
    await route.abort();
  });
  await page.evaluate(() => {
    sessionStorage.setItem("lifelens_desktop_server", "https://installed-smoke.invalid/api/v1");
  });

  await page.goto(new URL("/import/", url).href);
  await page.getByLabel("文件名").fill("installed-sample.md");
  await page.getByLabel("文件内容（ZIP 使用 Base64）").fill("# Windows 安装验收\n今天完成了合成测试笔记。");
  await page.getByRole("button", { name: "预览", exact: true }).click();
  await expect(page.getByRole("heading", { name: "预览：installed-sample.md" })).toBeVisible();
  await page.getByRole("button", { name: "保存并生成候选" }).click();
  await expect(page.getByRole("button", { name: "撤回资料" })).toBeVisible();
  await page.goto(new URL("/profile/", url).href);
  await page.getByRole("button", { name: "确认", exact: true }).click();
  await expect(page.getByText("已确认陈述。", { exact: true })).toBeVisible();

  await page.goto(new URL("/week/", url).href);
  const week = await page.getByLabel("选择一周").inputValue();
  await page.getByLabel("周可用分钟").fill("480");
  await page.getByLabel("本周目标").fill("验证已安装工作台");
  await page.getByRole("button", { name: "保存容量和目标" }).click();
  await expect(page.getByText("可新增 480 分钟")).toBeVisible();

  await page.goto(new URL("/planning/", url).href);
  await page.getByLabel("规划周").fill(week);
  await page.getByLabel("目标名称").fill("安装验收目标");
  await page.getByRole("button", { name: "保存目标" }).click();
  await page.getByRole("checkbox", { name: "安装验收目标" }).check();
  await page.getByRole("button", { name: "添加行动" }).click();
  await page.getByRole("group", { name: "行动 1" }).getByLabel("名称", { exact: true }).fill("合成行动");
  await page.getByRole("button", { name: "校验并保存草稿" }).click();
  await page.getByRole("button", { name: "激活", exact: true }).click();
  await page.getByText("记录实际投入", { exact: true }).click();
  await page.getByLabel("实际分钟（留空表示未知）").fill("30");
  await page.getByRole("button", { name: "保存投入" }).click();
  await expect(page.getByRole("status")).toHaveText("实际投入已保存。");

  await page.goto(new URL("/review/", url).href);
  await page.getByLabel("起始日期").fill(week);
  await page.getByLabel("观察与依据").fill("基于安装验收中记录的实际投入。");
  await page.getByRole("button", { name: "生成复盘", exact: true }).click();
  await expect(page.getByText(/已知投入 30 分钟/)).toBeVisible();
  const reviewSource = page.getByLabel("复盘报告使用的周期");
  await expect(reviewSource.locator("option")).toHaveCount(2);
  await reviewSource.selectOption({ index: 1 });
  await page.getByRole("button", { name: "生成复盘报告" }).click();
  const downloaded = page.waitForEvent("download");
  await page.getByRole("button", { name: "下载 Markdown" }).click();
  expect(await readFile(await (await downloaded).path(), "utf8")).toContain("已知实际投入 30 分钟");
  await page.getByRole("region", { name: "产物中心" }).getByRole("button", { name: "删除" }).click();
  await expect(page.getByLabel("复盘报告正文")).toHaveCount(0);
  expect(remoteRequests).toBe(0);
} finally {
  await browser.close();
}
