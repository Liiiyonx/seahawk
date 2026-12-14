/* CDP:关详情抽屉 → runtime 列表 → 编辑 → v14 → 保存为新版本。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  const clickBtn = (text) => {
    const btns = [...document.querySelectorAll("button")].filter(e => e.offsetParent);
    const el = btns.find(e => (e.innerText || "").trim() === text);
    if (!el) return null;
    const r = el.getBoundingClientRect();
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    for (const type of ["mouseover", "mousedown", "mouseup", "click"]) {
      el.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, clientX: cx, clientY: cy, view: window }));
    }
    return text;
  };
  // 1) 关抽屉
  console.log("close:", await page.evaluate(clickBtn, "关闭"));
  await page.waitForTimeout(4000);
  // 2) 确认列表行
  const hasRow = await page.evaluate(() => (document.body.innerText || "").includes("c6a2916a"));
  console.log("row:", hasRow);
  if (!hasRow) { console.log("body head:", (await page.evaluate(() => (document.body.innerText || "").slice(0, 300)))); await b.close(); return; }
  // 3) 点编辑(行内)
  const c1 = await page.evaluate(() => {
    const rows = [...document.querySelectorAll("tr")];
    const row = rows.find(r => (r.innerText || "").includes("c6a2916a"));
    const el = [...row.querySelectorAll("*")].find(e => (e.innerText || "").trim() === "编辑" && e.children.length === 0);
    if (!el) return "编辑 not found";
    const r = el.getBoundingClientRect();
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    for (const type of ["mouseover", "mousedown", "mouseup", "click"]) {
      el.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, clientX: cx, clientY: cy, view: window }));
    }
    return "clicked 编辑";
  });
  console.log(c1);
  await page.waitForTimeout(6000);
  // 4) 填 v14
  const filled = await page.evaluate(() => {
    const inp = document.querySelector("#versionName");
    if (!inp) return "no versionName";
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
    setter.call(inp, "v14");
    inp.dispatchEvent(new Event("input", { bubbles: true }));
    inp.dispatchEvent(new Event("change", { bubbles: true }));
    return inp.value;
  });
  console.log("version:", filled);
  await page.waitForTimeout(1500);
  // 5) 保存为新版本
  const saved = await page.evaluate(clickBtn, "保存为新版本");
  console.log("save:", saved);
  await page.waitForTimeout(8000);
  const st = await page.evaluate(() => {
    const t = document.body.innerText || "";
    return { hasSave: t.includes("保存为新版本"), tail: t.slice(-300) };
  });
  console.log("after:", JSON.stringify(st));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
