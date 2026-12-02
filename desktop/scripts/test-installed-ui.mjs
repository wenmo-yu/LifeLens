import { chromium, expect } from "../../frontend/node_modules/@playwright/test/index.mjs";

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
} finally {
  await browser.close();
}
