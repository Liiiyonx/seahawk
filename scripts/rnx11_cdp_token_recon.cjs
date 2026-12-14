/* CDP:侦察 SPA 的 storage 里的 CSRF/认证 token。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);

async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts")) || ctx.pages()[0];
  const out = await page.evaluate(() => {
    const res = { cookies: document.cookie.slice(0, 500), session: {}, local: {}, meta: [] };
    for (let i = 0; i < sessionStorage.length; i++) {
      const k = sessionStorage.key(i);
      if (/csrf|token|auth/i.test(k)) res.session[k] = (sessionStorage.getItem(k) || "").slice(0, 120);
    }
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i);
      if (/csrf|token|auth/i.test(k)) res.local[k] = (localStorage.getItem(k) || "").slice(0, 120);
    }
    for (const m of document.querySelectorAll("meta")) {
      if (/csrf|token/i.test(m.name || "")) res.meta.push({ name: m.name, content: (m.content || "").slice(0, 80) });
    }
    return res;
  });
  console.log(JSON.stringify(out, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 200)); process.exit(1); });
