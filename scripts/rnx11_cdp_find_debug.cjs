/* CDP:枚举 runtime/agent 页面的调试入口。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  // 先看 runtime 列表页 a1 行的操作
  await page.goto("https://console.huaweicloud.com/agentarts/?region=cn-southwest-2#/home/runtime/list", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(12000);
  const probe = await page.evaluate(() => {
    const row = [...document.querySelectorAll("tr")].find(r => (r.innerText || "").includes("2942d994"));
    if (!row) return { err: "a1 row not found" };
    const texts = [...row.querySelectorAll("*")].filter(e => (e.innerText || "").trim() && e.children.length === 0).map(e => (e.innerText || "").trim());
    return { a1_row_texts: [...new Set(texts)] };
  });
  console.log("a1 row:", JSON.stringify(probe));
  // 点行(选中)看是否出详情/调试
  const clicked = await page.evaluate(() => {
    const row = [...document.querySelectorAll("tr")].find(r => (r.innerText || "").includes("2942d994"));
    const nameEl = [...row.querySelectorAll("*")].find(e => (e.innerText || "").trim() === "agent-arts-rnx10-seasight-a1" && e.children.length === 0);
    if (!nameEl) return "no name el";
    const r = nameEl.getBoundingClientRect();
    for (const type of ["mouseover", "mousedown", "mouseup", "click"]) {
      nameEl.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2, view: window }));
    }
    return "clicked name";
  });
  console.log(clicked);
  await page.waitForTimeout(6000);
  // 现在页面上找"调试/预览/Playground/对话"按钮
  const btns = await page.evaluate(() => {
    const out = [];
    document.querySelectorAll("button, a, [role=tab], span[class*=tab]").forEach(e => {
      const t = (e.innerText || "").trim();
      if (t && t.length < 30 && e.offsetParent && /调试|预览|对话|测试|Playground|Debug|Chat|体验/.test(t)) out.push({ t, tag: e.tagName });
    });
    return out;
  });
  console.log("debug-like:", JSON.stringify(btns));
  const tail = await page.evaluate(() => (document.body.innerText || "").slice(-600));
  console.log("tail:", JSON.stringify(tail));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
