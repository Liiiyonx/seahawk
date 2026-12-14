/* CDP:列出 Identity Console 加载的 JS bundle,下载并 grep api_key/secret 格式线索。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
const fs = require("fs");
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agent-identity"));
  const js = await page.evaluate(() => performance.getEntriesByType("resource")
    .map(r => r.name).filter(u => /\.js(\?|$)/.test(u)));
  console.log("js files:", JSON.stringify(js.slice(0, 30)));
  fs.mkdirSync("C:/Users/Liii/Desktop/seahawk/artifacts/knowledge-citation-audit", { recursive: true });
  fs.writeFileSync("C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/identity_js_list.json", JSON.stringify(js));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 200)); process.exit(1); });
