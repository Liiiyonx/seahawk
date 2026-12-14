/* CDP:点 runtime 详情页 "CSMS secret not found / View details"。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("runtime/detail"));
  if (!page) { console.log("ERR: no runtime detail tab"); process.exit(1); }
  const clicked = await page.evaluate(() => {
    const els = [...document.querySelectorAll("a, span, button, div")];
    const el = els.reverse().find(e => (e.innerText || "").trim() === "View details" && e.children.length === 0);
    if (!el) return "not found";
    el.click();
    return "clicked";
  });
  console.log(clicked);
  await page.waitForTimeout(7000);
  console.log("url:", page.url().slice(-90));
  const text = await page.locator("body").first().innerText();
  console.log("=== body tail ===");
  console.log(JSON.stringify(text.slice(Math.max(0, text.length - 1800))));
  await page.screenshot({ path: "C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/cdp_csms_view.png" });
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
