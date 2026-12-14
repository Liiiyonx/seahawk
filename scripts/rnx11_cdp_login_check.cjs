/* CDP:检查登录态。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("huaweicloud")) || ctx.pages()[0];
  await page.waitForTimeout(6000);
  const t = await page.evaluate(() => (document.body.innerText || "").slice(0, 300));
  console.log("url:", page.url().slice(-60));
  console.log("logged in:", !t.includes("密码登录"));
  console.log("body:", JSON.stringify(t.slice(0, 200)));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 200)); process.exit(1); });
