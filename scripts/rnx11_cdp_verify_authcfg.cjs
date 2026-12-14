/* CDP:验证 identity authorizer-configuration 是否恢复。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
const ID = "agent-managed-seasight-governance-agent-vpc2";
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agent-identity"));
  const res = await page.evaluate(async (ID) => {
    const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
    const r = await fetch(`/agent-identity/rest/v1/workload-identities/${ID}/authorizer-configuration`, { credentials: "include", headers: { cftk } });
    const t = await r.text();
    return { status: r.status, body: t.slice(0, 600) };
  }, ID);
  console.log(JSON.stringify(res, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
