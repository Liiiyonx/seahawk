/* CDP:整页刷新 runtime 列表 → 编辑 → v14 → 保存为新版本。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  await page.goto("https://console.huaweicloud.com/agentarts/?region=cn-southwest-2#/home/runtime/list", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(12000);
  const clickBtn = (text) => {
    const btns = [...document.querySelectorAll("button")].filter(e => e.offsetParent);
    const el = btns.find(e => (e.innerText || "").trim() === text);
    if (!el) return null;
    const r = el.getBoundingClientRect();
    for (const type of ["mouseover", "mousedown", "mouseup", "click"]) {
      el.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2, view: window }));
    }
    return text;
  };
  let rowOk = false;
  for (let i = 0; i < 14; i++) {
    rowOk = await page.evaluate(() => (document.body.innerText || "").includes("c6a2916a"));
    if (rowOk) break;
    await page.waitForTimeout(3000);
  }
  console.log("row:", rowOk);
  if (!rowOk) { await b.close(); return; }
  const c1 = await page.evaluate(() => {
    const row = [...document.querySelectorAll("tr")].find(r => (r.innerText || "").includes("c6a2916a"));
    if (!row) return "no row";
    const el = [...row.querySelectorAll("*")].find(e => (e.innerText || "").trim() === "编辑" && e.children.length === 0);
    if (!el) return "no edit";
    const r = el.getBoundingClientRect();
    for (const type of ["mouseover", "mousedown", "mouseup", "click"]) {
      el.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2, view: window }));
    }
    return "clicked";
  });
  console.log("edit:", c1);
  await page.waitForTimeout(7000);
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
  console.log("save:", await page.evaluate(clickBtn, "保存为新版本"));
  await page.waitForTimeout(8000);
  const st = await page.evaluate(() => {
    const t = document.body.innerText || "";
    return { formOpen: t.includes("保存为新版本"), detailOpen: t.includes("创建访问方式") };
  });
  console.log("after:", JSON.stringify(st));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
