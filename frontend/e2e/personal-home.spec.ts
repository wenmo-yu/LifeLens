import { expect, test } from "@playwright/test";

test("personal home guides signed-out users to connect an account", async ({ page }) => {
  await page.goto("/home");
  await expect(page.getByRole("heading", { name: "我的主页" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "开始使用个人工作区" })).toBeVisible();
  await expect(page.getByRole("link", { name: "连接账户" })).toHaveAttribute("href", "/workspace");
  await expect(page.getByRole("heading", { name: "本周行动" })).toHaveCount(0);
});
