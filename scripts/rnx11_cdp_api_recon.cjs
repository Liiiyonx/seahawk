/* CDP:关抽屉 + 侦察 AgentArts SPA 的后端 API 调用清单。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);

async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts")) || ctx.pages()[0];
  await page.keyboard.press("Escape");
  await page.mouse.click(900, 400);
  await page.waitForTimeout(1000);
  const apis = await page.evaluate(() => {
    return performance.getEntriesByType("resource")
      .filter(r => r.initiatorType === "xmlhttprequest" || r.initiatorType === "fetch")
      .map(r => r.name)
      .filter(u => !/\.(js|css|png|svg|woff|gif|jpg|ico)(\?|$)/.test(u))
      .slice(-60);
  });
  console.log(JSON.stringify(apis, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 200)); process.exit(1); });
