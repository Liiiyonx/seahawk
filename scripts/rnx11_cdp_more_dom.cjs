/* CDP:DOM 层完整鼠标事件点击 vpc2 行 MoreOperation,检测下拉项。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  const before = await page.evaluate(() => (document.body.innerText || "").length);
  const clicked = await page.evaluate(() => {
    const rows = [...document.querySelectorAll("tr")];
    const row = rows.find(r => (r.innerText || "").includes("c6a2916a"));
    if (!row) return { err: "row not found" };
    // 找行内所有元素,列出文本
    const cand = [...row.querySelectorAll("*")].map(e => ({ tag: e.tagName, cls: (e.className || "").toString().slice(0, 45), text: (e.innerText || "").trim().slice(0, 30) })).filter(x => x.text);
    // MoreOperation:点它及其子元素
    const more = [...row.querySelectorAll("*")].filter(e => (e.innerText || "").trim().startsWith("More"));
    if (!more.length) return { err: "no More", cand };
    const el = more[more.length - 1];
    const r = el.getBoundingClientRect();
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    for (const type of ["mouseover", "mousemove", "mousedown", "mouseup", "click"]) {
      el.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, clientX: cx, clientY: cy, view: window }));
    }
    return { ok: true, rect: { x: Math.round(cx), y: Math.round(cy) }, text: (el.innerText || "").trim() };
  });
  console.log("click:", JSON.stringify(clicked).slice(0, 400));
  await page.waitForTimeout(2500);
  const after = await page.evaluate(() => {
    const t = document.body.innerText || "";
    return { len: t.length, tail: t.slice(-1200) };
  });
  console.log("after len:", after.len, "(before:", before + ")");
  console.log("tail:", JSON.stringify(after.tail));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
