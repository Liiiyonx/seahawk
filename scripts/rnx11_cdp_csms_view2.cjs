/* CDP:模糊定位 CSMS secret not found / View details 并点击。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("runtime/detail"));
  const probe = await page.evaluate(() => {
    // 深度搜索含 CSMS 的元素(含 shadow DOM 简单遍历)
    const hits = [];
    const walk = (root, tag) => {
      for (const el of root.querySelectorAll("*")) {
        if (el.shadowRoot) walk(el.shadowRoot, tag + "/shadow");
        const t = (el.textContent || "");
        if (t.includes("CSMS") && el.children.length <= 3) {
          hits.push({ tag, html: el.outerHTML.slice(0, 300) });
        }
      }
    };
    walk(document, "doc");
    // 找 View details 候选
    const vd = [];
    for (const el of document.querySelectorAll("*")) {
      const t = (el.innerText || "").trim();
      if (/view\s*details/i.test(t) && el.children.length === 0) vd.push(el.outerHTML.slice(0, 200));
      if (/view\s*details/i.test(t) && el.children.length <= 2 && el !== document.body) vd.push("[nchild] " + el.outerHTML.slice(0, 200));
    }
    return { hits: hits.slice(0, 8), vd: vd.slice(0, 10) };
  });
  console.log(JSON.stringify(probe, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
