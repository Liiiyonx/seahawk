/* CDP:等 runtime 行出现 → hook → MoreOperation 完整鼠标事件 → 下拉检测。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  // 等行出现
  let ok = false;
  for (let i = 0; i < 16; i++) {
    ok = await page.evaluate(() => (document.body.innerText || "").includes("c6a2916a"));
    if (ok) break;
    await page.waitForTimeout(3000);
  }
  console.log("row appeared:", ok);
  if (!ok) { console.log("body:", (await page.evaluate(() => (document.body.innerText || "").slice(0, 400)))); await b.close(); return; }
  // hook
  await page.evaluate(() => {
    if (window.__hookInstalled) return;
    window.__hookInstalled = true;
    window.__hooklog = [];
    const of = window.fetch;
    window.fetch = async function (input, init) {
      const method = (init && init.method) || (input instanceof Request ? input.method : "GET") || "GET";
      const url = typeof input === "string" ? input : (input && input.url) || "";
      if (!/^(GET|HEAD|OPTIONS)$/.test(method)) {
        window.__hooklog.push({ t: Date.now(), method, url: String(url).slice(0, 220), body: (init && init.body ? String(init.body).slice(0, 900) : null) });
      }
      return of.apply(this, arguments);
    };
  });
  // 行内文本
  const probe = await page.evaluate(() => {
    const rows = [...document.querySelectorAll("tr")];
    const row = rows.find(r => (r.innerText || "").includes("c6a2916a"));
    const all = [...row.querySelectorAll("*")].filter(e => (e.innerText || "").trim());
    const uniq = {};
    all.forEach(e => { const t = (e.innerText || "").trim(); if (!uniq[t]) uniq[t] = { tag: e.tagName, cls: (e.className || "").toString().slice(0, 45) }; });
    return { rowTexts: Object.keys(uniq).slice(0, 20) };
  });
  console.log("row texts:", JSON.stringify(probe));
  // 完整鼠标事件点 More
  const clicked = await page.evaluate(() => {
    const rows = [...document.querySelectorAll("tr")];
    const row = rows.find(r => (r.innerText || "").includes("c6a2916a"));
    const more = [...row.querySelectorAll("*")].filter(e => (e.innerText || "").trim().startsWith("More"));
    const el = more[more.length - 1];
    const r = el.getBoundingClientRect();
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    for (const type of ["mouseover", "mousemove", "mousedown", "mouseup", "click"]) {
      el.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, clientX: cx, clientY: cy, view: window }));
    }
    return "dispatched at " + Math.round(cx) + "," + Math.round(cy);
  });
  console.log(clicked);
  await page.waitForTimeout(2500);
  // 检查新出现的下拉(body 差异 + hooklog)
  const after = await page.evaluate(() => {
    const t = document.body.innerText || "";
    return { len: t.length, tail: t.slice(-1500), hooklog: (window.__hooklog || []).slice(-8) };
  });
  console.log("after len:", after.len);
  console.log("tail:", JSON.stringify(after.tail.slice(-900)));
  console.log("hooklog:", JSON.stringify(after.hooklog, null, 1).slice(0, 1200));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
