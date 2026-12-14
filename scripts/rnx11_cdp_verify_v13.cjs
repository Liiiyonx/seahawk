/* CDP:GET runtime 验证 v13 部署状态。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
const RUNTIME_ID = "c6a2916a-e501-41fb-b901-691f9ee874c4";
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  const res = await page.evaluate(async (RUNTIME_ID) => {
    const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
    const r = await fetch(`/agentarts/v1/core/runtimes/${RUNTIME_ID}`, { credentials: "include", headers: { cftk } });
    const j = JSON.parse(await r.text());
    return {
      status: r.status, runtime_status: j.status, latest_version: j.latest_version,
      updated_at: j.updated_at, version_created: j.version_detail?.created_at,
    };
  }, RUNTIME_ID);
  console.log(JSON.stringify(res, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
