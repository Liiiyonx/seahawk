/* CDP v2:确认登录态 → 点 Agent Identity 菜单 → 截图凭据页。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);

async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("huaweicloud")) || ctx.pages()[0];
  await page.goto("https://console.huaweicloud.com/agentarts/?region=cn-southwest-2#/home/runtime/list", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(9000);
  // 展开菜单并点 Agent Identity
  const menu = page.getByText("Agent Identity", { exact: true }).first();
  await menu.click({ timeout: 10000 });
  await page.waitForTimeout(8000);
  const text = await page.locator("body").first().innerText();
  console.log("url:", page.url().slice(-70));
  console.log("text[:700]:", text.slice(0, 700).replace(/\n/g, " | "));
  await page.screenshot({ path: "C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/cdp_identity_v2.png" });
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 250)); process.exit(1); });
