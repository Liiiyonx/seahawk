/* CDP:带 cftk 头侦察 vpc2 agent API(identity_configuration 现状)。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
const AGENT_ID = "8d0e4717-a94a-4d4b-9dc9-256ebb154fc2";
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  const res = await page.evaluate(async (AGENT_ID) => {
    const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
    async function req(u, method = "GET", body = null) {
      const headers = { "Content-Type": "application/json", "cftk": cftk, "cf2-cftk": cftk };
      const opt = { method, credentials: "include", headers };
      if (body) opt.body = JSON.stringify(body);
      const r = await fetch(u, opt);
      const t = await r.text().catch(() => "");
      return { status: r.status, body: t };
    }
    const out = { cftk_present: !!cftk };
    // 1) core agent
    const core = await req(`/agentarts/v1/core/agents/${AGENT_ID}`);
    out.core = { status: core.status, body: core.body.slice(0, 1200) };
    // 2) studio agent
    const studio = await req(`/agentarts/v1/studio/agents/${AGENT_ID}`);
    out.studio = { status: studio.status, body: studio.body.slice(0, 1200) };
    // 3) core runtime 列表里找 vpc2
    const rts = await req(`/agentarts/v1/core/runtimes?limit=50`);
    out.runtimes = { status: rts.status, body: rts.body.slice(0, 600) };
    return out;
  }, AGENT_ID);
  console.log(JSON.stringify(res, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
