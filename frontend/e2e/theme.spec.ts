import { expect, test } from "@playwright/test";

test("theme preference switches, persists, and offers system sync", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");

  await page.getByRole("button", { name: "切换浅色外观" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await expect.poll(() => page.evaluate(() => localStorage.getItem("lifelens:theme"))).toBe("light");

  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");

  await page.goto("/settings");
  await expect(page.getByRole("button", { name: "浅色 · 暖纸白" })).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "跟随系统" }).click();
  await expect.poll(() => page.evaluate(() => localStorage.getItem("lifelens:theme"))).toBe("system");

  await page.getByRole("button", { name: "深色 · 暖墨黑" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");

  await page.getByRole("button", { name: "切换浅色外观" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page.getByRole("button", { name: "切换深色外观" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
});
