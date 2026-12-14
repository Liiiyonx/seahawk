/* CDP:进 vpc2 agent 详情页,枚举部署按钮与 api_key 显示区。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("managed-agents"));
  if (!page) { console.log("ERR: no managed-agents tab"); process.exit(1); }
  // JS click vpc2 agent 名字
  const clicked = await page.evaluate(() => {
    const els = [...document.querySelectorAll("td, a, span, .link")];
    const el = els.find(e => (e.innerText || "").trim() === "seasight-governance-agent-vpc2");
    if (!el) return "name not found";
    el.click();
    return "clicked name";
  });
  console.log(clicked);
  await page.waitForTimeout(8000);
  console.log("url:", page.url().slice(-80));
  const text = await page.locator("body").first().innerText();
  // 关键区
  for (const kw of ["Deploy", "deploy", "Version", "api_key", "API Key", "API key", "Sync", "Update Version"]) {
    const i = text.indexOf(kw);
    if (i >= 0) console.log(`[${kw}] ctx:`, JSON.stringify(text.slice(Math.max(0, i - 60), i + 160).replace(/\n+/g, " | ")));
  }
  console.log("=== tail ===", JSON.stringify(text.slice(-900)));
  await page.screenshot({ path: "C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/cdp_agent_detail.png" });
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
