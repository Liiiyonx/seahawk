/* CDP:关导航 → 点"托管智能体"创建按钮 → 看表单结构。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  await page.keyboard.press("Escape");
  await page.waitForTimeout(1500);
  const c1 = await page.evaluate(() => {
    const el = [...document.querySelectorAll("button")].find(e => e.offsetParent && (e.innerText || "").trim() === "托管智能体");
    if (!el) return "not found";
    const r = el.getBoundingClientRect();
    for (const type of ["mouseover", "mousedown", "mouseup", "click"]) {
      el.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2, view: window }));
    }
    return "clicked";
  });
  console.log(c1);
  await page.waitForTimeout(6000);
  // 表单结构
  const form = await page.evaluate(() => {
    const inputs = [...document.querySelectorAll("input, textarea")].filter(e => e.offsetParent).map(e => ({
      id: e.id, ph: (e.placeholder || "").slice(0, 40), val: (e.value || "").slice(0, 60), tag: e.tagName,
    }));
    const labels = [...document.querySelectorAll("label")].filter(e => e.offsetParent).map(e => (e.innerText || "").trim().slice(0, 30));
    const btns = [...document.querySelectorAll("button")].filter(e => e.offsetParent && (e.innerText || "").trim()).map(e => (e.innerText || "").trim());
    return { url: location.hash, inputs: inputs.slice(0, 25), labels: [...new Set(labels)].slice(0, 40), btns: [...new Set(btns)].slice(0, 20) };
  });
  console.log(JSON.stringify(form, null, 1).slice(0, 3000));
  const log = await page.evaluate(() => (window.__hooklog || []).slice(-6));
  console.log("hooklog:", JSON.stringify(log, null, 1).slice(0, 1200));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
