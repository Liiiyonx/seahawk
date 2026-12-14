/* CDP:编辑→v14→保存(带行重试)。 */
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
    for (const type of ["mouseover", "mousedown", "mouseup", "click"]) {
      el.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2, view: window }));
    }
    return text;
  };
  // 等行渲染
  let rowOk = false;
  for (let i = 0; i < 10; i++) {
    rowOk = await page.evaluate(() => !![...document.querySelectorAll("tr")].find(r => (r.innerText || "").includes("c6a2916a")));
    if (rowOk) break;
    await page.waitForTimeout(2000);
  }
  console.log("row:", rowOk);
  // 点编辑
  let c1 = null;
  for (let i = 0; i < 5; i++) {
    c1 = await page.evaluate(() => {
      const row = [...document.querySelectorAll("tr")].find(r => (r.innerText || "").includes("c6a2916a"));
      if (!row) return "wait";
      const el = [...row.querySelectorAll("*")].find(e => (e.innerText || "").trim() === "编辑" && e.children.length === 0);
      if (!el) return "noEdit";
      const r = el.getBoundingClientRect();
      for (const type of ["mouseover", "mousedown", "mouseup", "click"]) {
        el.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2, view: window }));
      }
      return "clicked";
    });
    if (c1 === "clicked") break;
    await page.waitForTimeout(2500);
  }
  console.log("edit:", c1);
  await page.waitForTimeout(6000);
  // 填 v14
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
    return { hasSave: t.includes("保存为新版本"), hasClose: t.includes("关闭") };
  });
  console.log("after:", JSON.stringify(st));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
