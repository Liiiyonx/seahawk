/* CDP:a1 runtime 状态。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  const res = await page.evaluate(async () => {
    const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
    const r = await fetch(`/agentarts/v1/core/runtimes/2942d994-29fa-4f06-9290-9f023762762e`, { credentials: "include", headers: { cftk } });
    const j = JSON.parse(await r.text());
    return { status: r.status, rt: j.status, ver: j.latest_version, updated: j.updated_at };
  });
  console.log(JSON.stringify(res));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 200)); process.exit(1); });
