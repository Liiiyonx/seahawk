/* CDP:点 vpc2 行"更多操作"(中文界面),检测下拉项。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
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
  const clicked = await page.evaluate(() => {
    const rows = [...document.querySelectorAll("tr")];
    const row = rows.find(r => (r.innerText || "").includes("c6a2916a"));
    if (!row) return "row not found";
    const more = [...row.querySelectorAll("*")].filter(e => (e.innerText || "").trim() === "更多操作");
    if (!more.length) return "更多操作 not found";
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
  const after = await page.evaluate(() => {
    const t = document.body.innerText || "";
    return { len: t.length, tail: t.slice(-1000), hooklog: (window.__hooklog || []).slice(-6) };
  });
  console.log("tail:", JSON.stringify(after.tail));
  console.log("hooklog:", JSON.stringify(after.hooklog, null, 1).slice(0, 900));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
