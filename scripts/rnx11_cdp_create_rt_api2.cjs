/* CDP:POST 创建 runtime(带 identity_configuration)。 */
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
    async function req(u, method, body) {
      const r = await fetch(u, { method, credentials: "include", headers: { "Content-Type": "application/json", "cftk": cftk }, body: body ? JSON.stringify(body) : undefined });
      const t = await r.text().catch(() => "");
      return { status: r.status, body: t.slice(0, 900) };
    }
    const out = {};
    out.t2 = await req(`/agentarts/v1/core/runtimes`, "POST", {
      agent_id: AGENT_ID,
      name: "managed-seasight-governance-agent-vpc2",
      identity_configuration: {
        authorizer_type: "API_KEY",
        authorizer_configuration: {
          key_auth: { api_keys: [{ api_key_name: "APIKey-seasight-rnx08" }] },
        },
      },
    });
    return out;
  }, AGENT_ID);
  console.log(JSON.stringify(res, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
