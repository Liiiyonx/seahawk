/* CDP:SWR 组织/镜像状态侦察(经 console 代理)。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
const PROJECT = "01a0eaa0d6d473d6bb18f46bdd9eaef7";
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  const res = await page.evaluate(async (PROJECT) => {
    const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
    async function req(u) {
      const r = await fetch(u, { credentials: "include", headers: { "cftk": cftk, "Content-Type": "application/json" } });
      const t = await r.text().catch(() => "");
      return { status: r.status, body: t.slice(0, 500) };
    }
    const out = {};
    out.orgs = await req(`/swr/rest/v2/manage/orgs`);
    out.orgs2 = await req(`/swr/v2/manage/orgs`);
    out.repos = await req(`/swr/rest/v2/manage/repositories?namespace=agentarts-claw`);
    return out;
  }, PROJECT);
  console.log(JSON.stringify(res, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
