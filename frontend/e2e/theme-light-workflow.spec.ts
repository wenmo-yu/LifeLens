import { randomUUID } from "node:crypto";
import { expect, test } from "@playwright/test";

const registrationSecret = process.env.E2E_PERSONAL_REGISTRATION_SECRET;
const API_BASE = process.env.E2E_API_URL
  ?? (process.env.E2E_BASE_URL
    ? new URL(process.env.E2E_BASE_URL).origin.replace(/:\d+$/, ":8100")
    : "http://127.0.0.1:8100");

test("light theme stays consistent through record, plan, actual effort, review and export", async ({
  page, request,
}) => {
  test.skip(!registrationSecret, "Requires the isolated API with account registration enabled.");
  const consoleErrors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") consoleErrors.push(message.text());
  });
  page.on("pageerror", (error) => consoleErrors.push(String(error)));
  await page.addInitScript(() => localStorage.setItem("lifelens:theme", "light"));

  const user = `theme-light-${randomUUID().slice(0, 8)}`;
  const registration = await request.post(API_BASE + "/api/v1/auth/register", {
    headers: { "X-Registration-Secret": registrationSecret! },
    data: { user_id: user, name: "浅色验收" },
  });
  expect(registration.ok(), await registration.text()).toBeTruthy();
  const { token } = await registration.json();

  await page.goto("/workspace");
  await page.getByLabel("访问令牌").fill(token);
  await page.getByRole("button", { name: "连接工作台" }).click();
  await expect(page.getByRole("button", { name: "退出会话" })).toBeVisible();

  async function assertLight() {
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
    const colors = await page.evaluate(() =>
      [...document.querySelectorAll('meta[name="theme-color"]')].map((meta) => meta.getAttribute("content")));
    expect(colors.length).toBeGreaterThan(0);
    expect(colors.every((color) => color === "#f6f2e9")).toBe(true);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    expect(overflow).toBeLessThanOrEqual(1);
  }

  // Load the sample workspace so the review and plan pages have real evidence.
  await page.goto("/home");
  await assertLight();
  await page.getByRole("button", { name: "一键载入示例工作区" }).click();
  await expect(page.getByRole("status").filter({ hasText: "示例工作区已载入" })).toBeVisible();

  // 1. Write a personal record.
  const note = `浅色主题记录 ${Date.now()}`;
  await page.goto("/records");
  await page.getByLabel("记录正文").fill(note);
  await page.getByRole("button", { name: "保存记录" }).click();
  await expect(page.getByRole("button", { name: new RegExp(note) })).toBeVisible();
  await assertLight();

  // 2. Save the weekly available time and goal.
  await page.goto("/week");
  await page.getByLabel("本周可用时间（分钟）").fill("600");
  await page.getByRole("button", { name: "保存可用时间与目标" }).click();
  await expect(page.getByLabel("本周可用时间（分钟）")).toHaveValue("600");
  await assertLight();

  // 3. Review the actual effort and export a selective report containing the new record.
  await page.goto("/review");
  await expect(page.getByText(/实际投入 75 分钟/)).toBeVisible();
  await page.getByRole("button", { name: "选择要导出的内容" }).click();
  const claim = "【示例】把手机放到客厅后，我更容易在十一点前睡着。";
  await page.getByRole("checkbox", { name: claim }).check();
  await page.getByRole("button", { name: "预览实际正文" }).click();
  await expect(page.getByLabel("核对导出正文")).toHaveValue(/把手机放到客厅后/);
  await page.getByRole("button", { name: "确认并保存" }).click();
  await expect(page.getByRole("status").filter({ hasText: "选择性导出已保存" })).toBeVisible();
  await assertLight();

  // 4. Narrow viewport check in light mode.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/home");
  await assertLight();
  expect(consoleErrors).toEqual([]);
});
