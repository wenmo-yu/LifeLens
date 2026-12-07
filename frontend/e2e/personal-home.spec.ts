import { expect, test } from "@playwright/test";

test("personal home offers a task-oriented entry without exposing private data", async ({ page }) => {
  await page.goto("/home");
  await expect(page.getByRole("heading", { name: "我的主页" })).toBeVisible();
  await expect(page.getByText("从已有记录继续，而不是从空白页面开始")).toBeVisible();
  await expect(page.getByRole("link", { name: "个人档案 ↗" })).toBeVisible();
  await expect(page.getByRole("link", { name: "打开助手 ↗" })).toBeVisible();
  // No decorative score or fake trend should appear on a fresh session.
  await expect(page.getByText(/人生评分|增长曲线/)).toHaveCount(0);
});
