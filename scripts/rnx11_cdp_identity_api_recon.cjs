/* CDP:Identity Console 页面 recon——身份详情 API + key 相关端点。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  let page = ctx.pages().find(p => p.url().includes("agent-identity"));
  if (!page) page = await ctx.newPage();
  await page.goto("https://console.huaweicloud.com/agent-identity/?region=cn-southwest-2#/workloadIdentity/detail/agent-managed-seasight-governance-agent-vpc2/basic", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(10000);
  // 收集 performance API 调用
  const apis = await page.evaluate(() => performance.getEntriesByType("resource")
    .filter(r => r.initiatorType === "xmlhttprequest" || r.initiatorType === "fetch")
    .map(r => r.name)
    .filter(u => !/\.(js|css|png|svg|woff|gif|jpg|ico)(\?|$)/.test(u))
    .slice(-40));
  console.log("apis:", JSON.stringify(apis, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
