/* CDP:装XHR hook+检查弹窗+重点保存。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  await page.evaluate(() => {
    if (window.__xhrHook) return;
    window.__xhrHook = true;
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
      if (rec) rec.body = body ? String(body).slice(0, 1200) : null;
      return os.apply(this, arguments);
    };
  });
  // 页面状态:是否有弹窗按钮
  const st = await page.evaluate(() => {
    const btns = [...document.querySelectorAll("button")].filter(e => e.offsetParent).map(e => (e.innerText || "").trim()).filter(Boolean);
    const t = document.body.innerText || "";
    return { btns: [...new Set(btns)], hasConfirm: /确认|确定|是否/.test(t.slice(-800)), versionName: document.querySelector("#versionName")?.value };
  });
  console.log("state:", JSON.stringify(st).slice(0, 700));
  await page.waitForTimeout(1000);
  const log = await page.evaluate(() => (window.__hooklog || []).slice(-6));
  console.log("hooklog:", JSON.stringify(log, null, 1).slice(0, 2000));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
