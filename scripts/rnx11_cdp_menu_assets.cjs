/* CDP:左侧菜单 My Assets / Managed Agents → 找 vpc2 agent。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  let page = ctx.pages().find(p => p.url().includes("agentarts"));
  if (!page) page = await ctx.newPage();
  await page.goto("https://console.huaweicloud.com/agentarts/?region=cn-southwest-2#/home/overview", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(7000);
  // 枚举左侧菜单项
  const menu = await page.evaluate(() => {
    const out = [];
    document.querySelectorAll("li, a, [class*=menu] *").forEach(e => {
      const t = (e.innerText || "").trim();
      if (t && t.length < 45 && !t.includes("\n") && e.children.length <= 1) out.push({ t, tag: e.tagName, cls: (e.className || "").toString().slice(0, 30) });
    });
    return out;
  });
  console.log("menu items:", JSON.stringify(menu.slice(0, 40)));
  // 点 Managed Agents
  const clicked = await page.evaluate(() => {
    const els = [...document.querySelectorAll("li, a, span, div")];
    const el = els.find(e => e.children.length === 0 && (e.innerText || "").trim() === "Managed Agents");
    if (!el) return "not found";
    el.click();
    return "clicked";
  });
  console.log(clicked);
  await page.waitForTimeout(8000);
  console.log("url:", page.url().slice(-60));
  const text = await page.locator("body").first().innerText();
  console.log("hasVpc2:", text.includes("vpc2"));
  const i = text.indexOf("vpc2");
  if (i >= 0) console.log("ctx:", JSON.stringify(text.slice(Math.max(0, i - 200), i + 400)));
  await page.screenshot({ path: "C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/cdp_managed_agents.png" });
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
