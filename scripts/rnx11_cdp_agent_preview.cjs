/* CDP:managed-agents 列表 → 点击 vpc3 agent 行 → 找预览/调试。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  await page.goto("https://console.huaweicloud.com/agentarts/?region=cn-southwest-2#/home/managed-agents/agent", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(12000);
  // 行点击(vpc3 行)
  const c1 = await page.evaluate(() => {
    const row = [...document.querySelectorAll("tr")].find(r => (r.innerText || "").includes("seasight-governance-agent-vpc3"));
    if (!row) return "vpc3 row not found";
    // 点行内第一个单元格(非链接文字)
    const td = row.querySelector("td");
    const r = td.getBoundingClientRect();
    for (const type of ["mouseover", "mousedown", "mouseup", "click"]) {
      td.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, clientX: r.left + 10, clientY: r.top + r.height / 2, view: window }));
    }
    return "row clicked";
  });
  console.log(c1);
  await page.waitForTimeout(6000);
  console.log("url:", page.url().slice(-70));
  // 找预览/调试类 UI
  const probe = await page.evaluate(() => {
    const t = document.body.innerText || "";
    const found = {};
    for (const kw of ["预览", "调试", "对话", "测试", "Playground", "体验中心", "立即体验", "编辑", "详情", "版本"]) {
      found[kw] = t.includes(kw);
    }
    const btns = [...document.querySelectorAll("button, a")].filter(e => e.offsetParent && (e.innerText || "").trim()).map(e => (e.innerText || "").trim());
    return { found, btns: [...new Set(btns)].slice(0, 25), tail: t.slice(-400) };
  });
  console.log(JSON.stringify(probe, null, 1).slice(0, 1800));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
