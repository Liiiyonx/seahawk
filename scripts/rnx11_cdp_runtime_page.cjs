/* CDP:进入 Hosting and Running → Agent Runtime 页,枚举 runtime 条目与操作。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);

async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts")) || ctx.pages()[0];
  await page.goto("https://console.huaweicloud.com/agentarts/?region=cn-southwest-2#/home/runtime", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(9000);
  const text = await page.locator("body").first().innerText();
  console.log("url:", page.url().slice(-60));
  console.log("text[:700]:", text.slice(0, 700).replace(/\n/g, " | "));
  await page.screenshot({ path: "C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/cdp_runtime_page.png" });
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 200)); process.exit(1); });
