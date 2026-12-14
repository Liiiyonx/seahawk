/* CDP:AgentArts runtime 详情——用 JS click 进 vpc2 (c6a2916a) 详情,枚举 identity/inbound 配置。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  let page = ctx.pages().find(p => p.url().includes("agentarts"));
  if (!page) page = await ctx.newPage();
  await page.goto("https://console.huaweicloud.com/agentarts/?region=cn-southwest-2#/home/runtime/list", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(9000);
  // 找 c6a2916a 所在行,JS click 名字元素
  const clicked = await page.evaluate(() => {
    const cells = [...document.querySelectorAll("td, .table-column, span")];
    const el = cells.find(e => (e.innerText || "").includes("c6a2916a"));
    if (!el) return "not found";
    // 向上找行,点击行内第一个链接样式元素
    const row = el.closest("tr") || el.parentElement;
    const target = row.querySelector("a, .link, span[class*=link], span[class*=name]") || el;
    target.click();
    return "clicked:" + (target.innerText || "").slice(0, 50);
  });
  console.log(clicked);
  await page.waitForTimeout(8000);
  console.log("url:", page.url().slice(-80));
  const text = await page.locator("body").first().innerText();
  // 抓正文:从 "Runtime" 或最后一个 "Detail/Basic" 起截取
  const iAnchor = text.lastIndexOf("Inbound");
  const iBasic = text.indexOf("Basic Information");
  const i2 = iBasic >= 0 ? iBasic : 0;
  console.log("=== body tail ===");
  console.log(JSON.stringify(text.slice(Math.max(0, text.length - 2500))));
  await page.screenshot({ path: "C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/cdp_arts_runtime_detail.png" });
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
