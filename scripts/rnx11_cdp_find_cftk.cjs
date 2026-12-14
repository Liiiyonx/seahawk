/* CDP:搜 localStorage/sessionStorage/cookies 里的 cftk/csrf 类键值。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  if (!page) { console.log("no agentarts tab"); process.exit(1); }
  const out = await page.evaluate(() => {
    const found = {};
    const scan = (store, name) => {
      for (let i = 0; i < store.length; i++) {
        const k = store.key(i);
        if (/cftk|csrf|cf2|token/i.test(k)) {
          const v = store.getItem(k);
          found[`${name}:${k}`] = v.length > 120 ? v.slice(0, 120) + "..." : v;
        }
      }
    };
    scan(window.localStorage, "local");
    scan(window.sessionStorage, "session");
    const cookies = document.cookie.split(/;\s*/).filter(c => /cftk|csrf|cf2/i.test(c));
    found.cookies = cookies.map(c => c.slice(0, 100));
    // 全局变量
    for (const k of ["CSRF_TOKEN", "cftk", "CFTK"]) {
      if (window[k] !== undefined) found[`window.${k}`] = String(window[k]).slice(0, 120);
    }
    return found;
  });
  console.log(JSON.stringify(out, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
