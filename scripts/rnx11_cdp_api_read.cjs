/* CDP:读取 workload-identity 与 agent 详情的完整 JSON(同源 fetch 带 cookie)。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);

async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts")) || ctx.pages()[0];
  const data = await page.evaluate(async () => {
    async function get(u) {
      const r = await fetch(u, { credentials: "include" });
      let body = "";
      try { body = await r.text(); } catch (e) { body = ""; }
      return { status: r.status, body: body.slice(0, 3000) };
    }
    const out = {};
    out.identity = await get("/agentarts/v1/workload-identities/agent-managed-seasight-governance-agent-vpc2");
    out.authcfg = await get("/agentarts/v1/workload-identities/agent-managed-seasight-governance-agent-vpc2/authorizer-configuration");
    out.agent = await get("/agentarts/v1/core/agents/8d0e4717-a94a-4d4b-9dc9-256ebb154fc2");
    return out;
  });
  for (const k of Object.keys(data)) {
    console.log(`=== ${k} [${data[k].status}] ===`);
    console.log(data[k].body.slice(0, 1600));
  }
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 200)); process.exit(1); });
