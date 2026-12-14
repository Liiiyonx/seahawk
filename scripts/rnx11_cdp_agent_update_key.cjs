/* CDP:读 vpc2 agent 完整定义 → 定位 identity_configuration → 改 API key → 读回。 */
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
      const headers = { "Content-Type": "application/json", "cftk": cftk };
      const opt = { method, credentials: "include", headers };
      if (body) opt.body = JSON.stringify(body);
      const r = await fetch(u, opt);
      const t = await r.text().catch(() => "");
      return { status: r.status, body: t };
    }
    const out = {};
    const cur = await req(`/agentarts/v1/core/agents/${AGENT_ID}`);
    if (cur.status !== 200) return { get_fail: cur.status, body: cur.body.slice(0, 300) };
    const agent = JSON.parse(cur.body);
    // 找 identity_configuration
    const idc = agent.identity_configuration;
    out.has_identity_configuration = !!idc;
    if (idc) {
      out.idc_shape = JSON.stringify(idc).slice(0, 900);
    } else {
      out.agent_keys = Object.keys(agent);
    }
    return out;
  }, AGENT_ID);
  console.log(JSON.stringify(res, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
