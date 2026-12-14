/* ECS 控制台：定位 ecs-6b91 并开机（分步模式：find 只看状态，poweron 执行点击）。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
const ECS_URL = "https://console.huaweicloud.com/ecs/?region=cn-southwest-2#/ecs/manager/mgrList";

async function main() {
  const mode = process.argv[2] || "find";
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  let page = ctx.pages().find((p) => p.url().includes("/ecs/"));
  if (!page) page = await ctx.newPage();
  await page.goto(ECS_URL, { waitUntil: "domcontentloaded", timeout: 40000 });
  await page.waitForTimeout(6000);
  // 搜索 ecs-6b91
  try {
    const search = page.locator("input[placeholder*='实例名称'], input[placeholder*='请输入']").first();
    await search.fill("ecs-6b91");
    await page.keyboard.press("Enter");
    await page.waitForTimeout(3000);
  } catch (e) { console.log("search box:", e.message.slice(0, 80)); }
  const text = await page.locator("body").innerText().catch(() => "");
  const fs = require("fs");
  const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
  fs.mkdirSync("C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/cdp-console-kit", { recursive: true });
  await page.screenshot({ path: `C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/cdp-console-kit/ecs-${mode}-${stamp}.png` });
  // 提取实例行片段
  const idx = text.indexOf("ecs-6b91");
  console.log("instance row:", idx >= 0 ? text.slice(Math.max(0, idx - 60), idx + 220).replace(/\n+/g, " | ") : "未找到 ecs-6b91 行");
  console.log("状态关键词:", { 关机: text.includes("关机"), 运行中: text.includes("运行中"), 启动中: text.includes("启动中") });
  if (mode === "poweron" && idx >= 0) {
    // 行内“开机”按钮（ECS 列表行操作）
    const btn = page.locator("button:has-text('开机')").first();
    const visible = await btn.isVisible().catch(() => false);
    console.log("开机按钮可见:", visible);
    if (visible) {
      await btn.click();
      await page.waitForTimeout(2500);
      // 确认弹窗（若有）
      const confirm = page.locator(".el-dialog__footer button:has-text('确定'), .eui-dialog button:has-text('确定')").first();
      if (await confirm.isVisible().catch(() => false)) {
        await confirm.click();
        console.log("确认弹窗已点确定");
      }
      await page.waitForTimeout(4000);
      const text2 = await page.locator("body").innerText();
      console.log("点击后状态:", { 启动中: text2.includes("启动中"), 运行中: text2.includes("运行中") });
      await page.screenshot({ path: `C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/cdp-console-kit/ecs-poweron-after-${stamp}.png` });
    }
  }
  await b.close();
}
main().catch((e) => { console.error(e.message || e); process.exit(1); });
