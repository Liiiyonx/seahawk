/* CDP:vpc2 身份详情页全文读取(跳过导航),找 API key 配置。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("workloadIdentity"));
  const text = await page.locator("body").first().innerText();
  // 找 "Last Modified" 之后的主内容(跳过顶部服务导航)
  const i = text.indexOf("Authentication Type");
  console.log("=== main content ===");
  console.log(JSON.stringify(text.slice(Math.max(0, i - 100), i + 2500)));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
