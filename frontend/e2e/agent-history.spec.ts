import { expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import path from "node:path";

const database = process.env.DATABASE_URL ?? "";
const isTestDb = database.startsWith("sqlite+aiosqlite:///") && path.basename(database) === "e2e.db";

function seed(userId: string, count: number) {
  const script = [
    "import asyncio, sys",
    "from app.core.database import SessionFactory",
    "from app.runtime.agent import store",
    "async def seed():",
    "    owner, count = sys.argv[1], int(sys.argv[2])",
    "    async with SessionFactory.begin() as db:",
    "        rows = await store.list_sessions(db, owner)",
    "        session = rows[0] if rows else await store.create_session(db, user_id=owner, title='Long history')",
    "        for seq in range(session.head_revision + 1, session.head_revision + count + 1):",
    "            text = f'History message {seq:04d}'",
    "            if seq == 151:",
    "                text += '\\n## Results\\n| Skill | Status |\\n| --- | --- |\\n| SQL | Check |\\n<b>Plain HTML</b>\\n[Bad URL](data:text/plain,example)'",
    "            await store.append_message(db, record=session, role='assistant', content=text)",
    "asyncio.run(seed())",
  ].join("\n");
  execFileSync(process.env.E2E_PYTHON ?? "python", ["-c", script, userId, String(count)], {
    cwd: path.resolve("../backend"),
    env: { ...process.env, PYTHONUTF8: "1" },
  });
}

test("keeps new answers and loads older history after 150 messages", async ({ page }) => {
  test.skip(!isTestDb, "Requires the isolated SQLite e2e.db used by the browser suite.");
  const user = "agent-history-" + Date.now();
  seed(user, 150);
  await page.goto("/agent");
  await page.locator(".agent-demouser summary").click();
  await page.getByLabel(/用户标识/).fill(user);
  await page.getByRole("button", { name: "Long history" }).click();
  await expect(page.getByText("History message 0150", { exact: true })).toHaveCount(1);
  await expect(page.getByText("History message 0001", { exact: true })).toHaveCount(0);
  seed(user, 1);
  await expect(page.getByText("History message 0151", { exact: true })).toHaveCount(1);
  await expect(page.getByRole("columnheader", { name: "Skill" })).toHaveCount(1);
  await expect(page.getByText("<b>Plain HTML</b>", { exact: true })).toHaveCount(1);
  await expect(page.getByRole("link", { name: "Bad URL" })).toHaveCount(0);
  const older = page.getByRole("button", { name: "加载较早的消息" });
  for (let pageNumber = 0; pageNumber < 3; pageNumber++) {
    await older.click();
    await expect(page.locator(".agent-history article")).toHaveCount(
      Math.min(151, 41 + (pageNumber + 1) * 40),
    );
  }
  await expect(page.getByText("History message 0001", { exact: true })).toHaveCount(1);
  await expect(page.getByText("History message 0151", { exact: true })).toHaveCount(1);
  await page.locator(".agent-form").getByText("导入附件", { exact: true }).click();
  await page.getByLabel("选择简历或项目文档").setInputFiles({
    name: "history-work-sample.md",
    mimeType: "text/markdown",
    buffer: Buffer.from("# Project\nBuilt a Python tool for the team."),
  });
  await page.getByRole("button", { name: "导入到资料库" }).click();
  await expect(page.getByText(/附件已交给后台导入/)).toBeVisible();
  await page.getByRole("link", { name: "导入资料与查看画像" }).click();
  await expect(page.getByLabel("用户标识")).toHaveValue(user);
});
