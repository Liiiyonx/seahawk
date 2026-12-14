/* CDP:runtime 列表 → vpc2 行 MoreOperation → 枚举下拉菜单项。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  let page = ctx.pages().find(p => p.url().includes("agentarts") && p.url().includes("runtime"));
  if (!page) {
    page = ctx.pages().find(p => p.url().includes("agentarts"));
    await page.goto("https://console.huaweicloud.com/agentarts/?region=cn-southwest-2#/home/runtime/list", { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(9000);
  }
  // 点 vpc2 行 MoreOperation
  const clicked = await page.evaluate(() => {
    const rows = [...document.querySelectorAll("tr")];
    const row = rows.find(r => (r.innerText || "").includes("c6a2916a"));
    if (!row) return "row not found";
    const el = [...row.querySelectorAll("a, span, button, div")].find(e => (e.innerText || "").trim() === "MoreOperation" || (e.innerText || "").trim().startsWith("More"));
    if (!el) return "more not found";
    el.click();
    return "clicked More";
  });
  console.log(clicked);
  await page.waitForTimeout(3000);
  // 枚举出现的下拉项
  const items = await page.evaluate(() => {
    const out = [];
    document.querySelectorAll("[class*=dropdown] li, [class*=menu] li, [class*=drop] li, [role=menuitem], [class*=option]").forEach(e => {
      const t = (e.innerText || "").trim();
      if (t && t.length < 50 && !t.includes("\n")) out.push({ t, visible: !!e.offsetParent });
    });
    return out;
  });
  console.log("dropdown items:", JSON.stringify(items));
  await page.screenshot({ path: "C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/cdp_more_ops.png" });
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
