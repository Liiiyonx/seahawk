/* CDP 连接 Chrome,验证 AgentArts 登录态与页面状态。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);

async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts")) || ctx.pages()[0];
  console.log("page:", page.url().slice(0, 110));
  await page.waitForTimeout(4000);
  const text = await page.locator("body").innerText();
  console.log("body[:600]:", text.slice(0, 600).replace(/\n/g, " | "));
  await page.screenshot({ path: "C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/cdp_state.png" });
  console.log("logged-in:", text.includes("hid_b7bcgi") || text.includes("CN Southwest"));
  console.log("has managed-agents menu:", text.includes("Managed Agents"));
  await b.close();
}
main().catch(e => { console.error(e); process.exit(1); });
