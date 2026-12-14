/* CDP:vpc2 身份详情页 tab 枚举 + 全文(截取正文区)。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const pages = ctx.pages().map(p => p.url());
  console.log("tabs:", JSON.stringify(pages.map(u => u.slice(-60))));
  const page = ctx.pages().find(p => p.url().includes("workloadIdentity/detail"));
  if (!page) { console.log("no detail tab open"); await b.close(); return; }
  // tab 列表
  const tabs = await page.evaluate(() => {
    const out = [];
    document.querySelectorAll("[role=tab], .tabs__item, .cloud-tabs li, a[href*=detail]").forEach(el => {
      const t = (el.innerText || "").trim();
      if (t && t.length < 40) out.push({ text: t, cls: el.className.slice(0, 40) });
    });
    return out;
  });
  console.log("tabs found:", JSON.stringify(tabs));
  // 页面上所有可点文本按钮
  const btns = await page.evaluate(() => {
    const out = [];
    document.querySelectorAll("button, a").forEach(el => {
      const t = (el.innerText || "").trim();
      if (t && t.length < 50 && !t.includes("\n")) out.push(t);
    });
    return [...new Set(out)];
  });
  console.log("buttons:", JSON.stringify(btns.slice(0, 60)));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
