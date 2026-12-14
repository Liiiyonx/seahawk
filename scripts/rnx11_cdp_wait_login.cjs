/* 轮询等待华为云控制台登录完成（CDP 9222），登录后退出码 0（供主代理接管）。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);

async function main() {
  const deadline = Date.now() + 30 * 60 * 1000; // 最长等 30 分钟
  while (Date.now() < deadline) {
    try {
      const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
      const ctx = b.contexts()[0];
      const pages = ctx.pages();
      const consoleTab = pages.find((p) => p.url().includes("console.huaweicloud.com") && !p.url().includes("authui/login"));
      if (consoleTab) {
        await consoleTab.waitForTimeout(2500);
        const text = await consoleTab.locator("body").innerText().catch(() => "");
        const logged = text.includes("hid_b7bcgi") || text.includes("服务列表") || text.includes("总览") || /cn-southwest|CN South/i.test(text);
        console.log("LOGIN_DETECTED url=", consoleTab.url().slice(0, 100), "logged=", logged);
        await b.close();
        process.exit(logged ? 0 : 1);
      }
      await b.close();
    } catch (e) {
      console.log("cdp error:", e.message || e);
    }
    await new Promise((r) => setTimeout(r, 20000));
  }
  console.log("TIMEOUT 未检测到登录");
  process.exit(1);
}
main().catch((e) => { console.error(e.message || e); process.exit(1); });
