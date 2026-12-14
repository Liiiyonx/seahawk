/* CDP:检查页面渲染状态 + 强制重新导航。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  const st = await page.evaluate(() => ({
    bodyLen: (document.body.innerText || "").length,
    bodyHead: (document.body.innerText || "").slice(0, 200),
    readyState: document.readyState,
    hookInstalled: !!window.__hookInstalled,
    hasRuntimeRows: (document.body.innerText || "").includes("c6a2916a"),
  }));
  console.log("state:", JSON.stringify(st, null, 1));
  if (!st.hasRuntimeRows) {
    await page.goto("https://console.huaweicloud.com/agentarts/?region=cn-southwest-2#/home/runtime/list", { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(12000);
    const st2 = await page.evaluate(() => ({
      bodyLen: (document.body.innerText || "").length,
      hasRuntimeRows: (document.body.innerText || "").includes("c6a2916a"),
      hookInstalled: !!window.__hookInstalled,
    }));
    console.log("after goto:", JSON.stringify(st2));
    // 重装 hook
    if (!st2.hookInstalled) {
      await page.evaluate(() => {
        window.__hookInstalled = true;
        window.__hooklog = [];
        const of = window.fetch;
        window.fetch = async function (input, init) {
          const method = (init && init.method) || (input instanceof Request ? input.method : "GET") || "GET";
          const url = typeof input === "string" ? input : (input && input.url) || "";
          if (!/^(GET|HEAD|OPTIONS)$/.test(method)) {
            window.__hooklog.push({ t: Date.now(), method, url: String(url).slice(0, 220), body: (init && init.body ? String(init.body).slice(0, 800) : null) });
          }
          return of.apply(this, arguments);
        };
        return "installed";
      });
      console.log("hook reinstalled");
    }
  }
  await page.bringToFront();
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
