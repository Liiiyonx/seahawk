/* CDP:删新 runtime → 重建(identity_configuration 最小,平台自动生成 key)。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
const fs = require("fs");
const AGENT_ID = "8d0e4717-a94a-4d4b-9dc9-256ebb154fc2";
const OLD_RT = "2e983b09-0a82-4222-9ed5-7d734b81d80e";
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  const snap = JSON.parse(fs.readFileSync("C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/vpc2_runtime_snapshot.json", "utf-8"));
  const vd = JSON.parse(snap.runtime.body).version_detail;
  const desc = JSON.parse(snap.runtime.body).description;
  const res = await page.evaluate(async ({ AGENT_ID, OLD_RT, vd, desc }) => {
    const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
    async function req(u, method, body) {
      const r = await fetch(u, { method, credentials: "include", headers: { "Content-Type": "application/json", "cftk": cftk }, body: body ? JSON.stringify(body) : undefined });
      const t = await r.text().catch(() => "");
      return { status: r.status, body: t.slice(0, 900) };
    }
    const out = {};
    out.del = await req(`/agentarts/v1/core/runtimes/${OLD_RT}`, "DELETE");
    // 重建:最小 identity(平台自动生成 key)
    out.create = await req(`/agentarts/v1/core/runtimes`, "POST", {
      agent_id: AGENT_ID,
      name: "managed-seasight-governance-agent-vpc2",
      description: desc,
      identity_configuration: { authorizer_type: "API_KEY", authorizer_configuration: { key_auth: { api_keys: [] } } },
      artifact_source: vd.artifact_source,
      network_config: vd.network_config,
      environment_variables: vd.environment_variables,
      invoke_config: vd.invoke_config,
      observability: vd.observability,
      execution_agency_name: vd.execution_agency_name,
      storage_config: vd.storage_config,
      specs: vd.specs,
      lifecycle_config: vd.lifecycle_config,
    });
    return out;
  }, { AGENT_ID, OLD_RT, vd, desc });
  console.log(JSON.stringify(res, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
