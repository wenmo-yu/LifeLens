import { expect, test } from "@playwright/test";

test("personal home offers a task-oriented entry without exposing private data", async ({ page }) => {
  await page.goto("/home");
  await expect(page.getByRole("heading", { name: "我的主页" })).toBeVisible();
  await expect(page.getByText("从已有记录继续，而不是从空白页面开始")).toBeVisible();
  for (const title of [
    "待确认资料", "本周剩余时间", "当前发展目标", "本周行动",
    "最近个人洞察", "最近重要经历", "本机待恢复任务",
  ]) {
    await expect(page.getByRole("heading", { name: title })).toBeVisible();
  }
  await expect(page.getByRole("link", { name: "去核对 ↗" })).toBeVisible();
  await expect(page.getByRole("link", { name: "查看周历 ↗" })).toBeVisible();
  // No decorative score or fake trend should appear on a fresh session.
  await expect(page.getByText(/人生评分|增长曲线/)).toHaveCount(0);
  await expect(page.getByText(/读取失败，请检查登录状态/).first()).toBeVisible();
});
