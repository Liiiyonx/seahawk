/* CDP 修正版:关抽屉→进vpc2详情→用 first() 读文本→枚举元素。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);

async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts")) || ctx.pages()[0];
  await page.keyboard.press("Escape");
  await page.goto("https://console.huaweicloud.com/agentarts/?region=cn-southwest-2#/home/managed-agents", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(9000);
  await page.getByText("seasight-governance-agent-vpc2", { exact: true }).first().click();
  await page.waitForTimeout(8000);
  console.log("url:", page.url().slice(0, 120));
  const text = await page.locator("body").first().innerText();
  console.log("=== text[:900] ===");
  console.log(text.slice(0, 900).replace(/\n/g, " | "));
  for (const kw of ["CSMS", "API Key", "Deploy", "Sync", "More"]) {
    const i = text.indexOf(kw);
    if (i >= 0) console.log(`[${kw}] ctx:`, text.slice(Math.max(0, i - 50), i + 100).replace(/\n/g, " | "));
  }
  const els = await page.evaluate(() => {
    const items = [];
    for (const el of document.querySelectorAll("button, a, [role=button]")) {
      const t = (el.innerText || "").trim().slice(0, 40);
      const r = el.getBoundingClientRect();
      if (t && r.width > 0 && r.height > 0 && r.top >= 0 && r.top < 1000) items.push({ tag: el.tagName, text: t, y: Math.round(r.top) });
    }
    return items.slice(0, 50);
  });
  console.log("=== interactive ===");
  console.log(JSON.stringify(els, null, 0));
  await page.screenshot({ path: "C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/cdp_vpc2_detail.png" });
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 200)); process.exit(1); });
