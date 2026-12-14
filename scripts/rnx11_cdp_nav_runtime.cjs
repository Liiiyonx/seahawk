/* CDP:展开 Hosting and Running 菜单 → 点 Agent Runtime → 找 vpc2 runtime 条目。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);

async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("huaweicloud")) || ctx.pages()[0];
  // 点左侧 "Hosting and Running"(展开)
  await page.getByText("Hosting and Running", { exact: false }).first().click();
  await page.waitForTimeout(2000);
  // 点 Agent Runtime 子菜单
  await page.getByText("Agent Runtime", { exact: true }).first().click();
  await page.waitForTimeout(8000);
  const text = await page.locator("body").first().innerText();
  console.log("url:", page.url().slice(-60));
  console.log("has vpc2 runtime:", text.includes("c6a2916a"));
  const i = text.indexOf("Runtime (");
  if (i >= 0) console.log("runtimes:", text.slice(i, i + 60));
  await page.screenshot({ path: "C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/cdp_runtime_v2.png" });
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 200)); process.exit(1); });
