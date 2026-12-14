/* CDP:在 AgentArts 页面注入 fetch/XHR hook,记录变更类请求。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  await page.evaluate(() => {
    if (window.__hookInstalled) return "already";
    window.__hookInstalled = true;
    window.__hooklog = [];
    const of = window.fetch;
    window.fetch = async function (input, init) {
      const method = (init && init.method) || (input instanceof Request ? input.method : "GET") || "GET";
      const url = typeof input === "string" ? input : (input && input.url) || "";
      if (!/^(GET|HEAD|OPTIONS)$/.test(method)) {
        window.__hooklog.push({
          t: Date.now(), method, url: String(url).slice(0, 200),
          body: (init && init.body ? String(init.body).slice(0, 600) : null),
        });
      }
      return of.apply(this, arguments);
    };
    const oo = XMLHttpRequest.prototype.open;
    XMLHttpRequest.prototype.open = function (method, url) {
      this.__m = method; this.__u = url;
      if (!/^(GET|HEAD|OPTIONS)$/.test(method)) {
        window.__hooklog.push({ t: Date.now(), method, url: String(url).slice(0, 200), body: null, xhr: true });
      }
      return oo.apply(this, arguments);
    };
    return "installed";
  });
  console.log("hook installed");
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 200)); process.exit(1); });
