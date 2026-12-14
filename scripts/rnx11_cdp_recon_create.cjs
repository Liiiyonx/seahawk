/* CDP:runtime 列表页顶部按钮侦察 + hook 安装。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  await page.goto("https://console.huaweicloud.com/agentarts/?region=cn-southwest-2#/home/runtime/list", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(12000);
  const btns = await page.evaluate(() => {
    const out = [];
    document.querySelectorAll("button, a").forEach(e => {
      const t = (e.innerText || "").trim();
      if (t && t.length < 30 && e.offsetParent) out.push({ t, tag: e.tagName });
    });
    return out;
  });
  console.log("page buttons:", JSON.stringify(btns));
  // hook
  await page.evaluate(() => {
    window.__hookInstalled = true;
    window.__hooklog = [];
    const of = window.fetch;
    window.fetch = async function (input, init) {
      const method = (init && init.method) || (input instanceof Request ? input.method : "GET") || "GET";
      const url = typeof input === "string" ? input : (input && input.url) || "";
      if (!/^(GET|HEAD|OPTIONS)$/.test(method)) {
        window.__hooklog.push({ t: Date.now(), method, url: String(url).slice(0, 220), body: (init && init.body ? String(init.body).slice(0, 1500) : null) });
      }
      return of.apply(this, arguments);
    };
    const oo = XMLHttpRequest.prototype.open;
    XMLHttpRequest.prototype.open = function (method, url) {
      this.__m = method; this.__u = url;
      if (!/^(GET|HEAD|OPTIONS)$/.test(method)) {
        (window.__hooklog = window.__hooklog || []).push({ t: Date.now(), method, url: String(url).slice(0, 220), xhr: true });
      }
      return oo.apply(this, arguments);
    };
    const os = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.send = function (body) {
      const rec = (window.__hooklog || []).filter(r => r.xhr).pop();
      if (rec) rec.body = body ? String(body).slice(0, 1500) : null;
      return os.apply(this, arguments);
    };
  });
  console.log("hook installed");
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
