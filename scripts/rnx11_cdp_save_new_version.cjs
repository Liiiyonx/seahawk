/* CDP:点"保存为新版本"完成同步部署。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  const saved = await page.evaluate(() => {
    const btns = [...document.querySelectorAll("button")].filter(e => e.offsetParent);
    const el = btns.find(e => (e.innerText || "").trim() === "保存为新版本");
    if (!el) return "not found";
    const r = el.getBoundingClientRect();
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    for (const type of ["mouseover", "mousedown", "mouseup", "click"]) {
      el.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, clientX: cx, clientY: cy, view: window }));
    }
    return "clicked at " + Math.round(cx) + "," + Math.round(cy);
  });
  console.log(saved);
  await page.waitForTimeout(8000);
  const log = await page.evaluate(() => {
    const t = (document.body.innerText || "");
    return { hooklog: (window.__hooklog || []).slice(-8), tail: t.slice(-500) };
  });
  console.log("hooklog:", JSON.stringify(log.hooklog, null, 1).slice(0, 2200));
  console.log("tail:", JSON.stringify(log.tail));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
