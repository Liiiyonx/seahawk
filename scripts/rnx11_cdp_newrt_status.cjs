/* CDP:新 runtime 状态检查。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
const RID = "2e983b09-0a82-4222-9ed5-7d734b81d80e";
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  const res = await page.evaluate(async (RID) => {
    const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
    const r = await fetch(`/agentarts/v1/core/runtimes/${RID}`, { credentials: "include", headers: { cftk } });
    const j = JSON.parse(await r.text());
    return { status: r.status, rt_status: j.status, ver: j.latest_version, updated: j.updated_at, urn_ok: (j.workload_identity_urn || "").includes("vpc2") };
  }, RID);
  console.log(JSON.stringify(res));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 200)); process.exit(1); });
