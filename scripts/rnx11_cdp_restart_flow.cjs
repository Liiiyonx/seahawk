/* CDP:重启后完整流程——列表加载+hook+MoreOperation点击+下拉检测。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  let page = ctx.pages().find(p => p.url().includes("agentarts"));
  if (!page) page = await ctx.newPage();
  await page.goto("https://console.huaweicloud.com/agentarts/?region=cn-southwest-2#/home/runtime/list", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(12000);
  const st = await page.evaluate(() => ({
    len: (document.body.innerText || "").length,
    hasRow: (document.body.innerText || "").includes("c6a2916a"),
  }));
  console.log("page:", JSON.stringify(st));
  // 装 hook
  await page.evaluate(() => {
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
  // MoreOperation 行内所有候选
  const probe = await page.evaluate(() => {
    const rows = [...document.querySelectorAll("tr")];
    const row = rows.find(r => (r.innerText || "").includes("c6a2916a"));
    if (!row) return { err: "row not found" };
    const all = [...row.querySelectorAll("*")].filter(e => (e.innerText || "").trim());
    const uniq = {};
    all.forEach(e => { const t = (e.innerText || "").trim(); if (!uniq[t]) uniq[t] = { tag: e.tagName, cls: (e.className || "").toString().slice(0, 40) }; });
    return { rowTexts: Object.keys(uniq) };
  });
  console.log("row texts:", JSON.stringify(probe));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
