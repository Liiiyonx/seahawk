/* CDP:删 cbc964fd → 重建(identity_configuration 带 key 名+值)。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
const fs = require("fs");
const DEFAULT_SECRET_ENV = process.env.SEASIGHT_AGENTARTS_ENV || "D:/VeriCall_data/secrets/seasight_agentarts.env";
function loadSecretEnv() {
  const values = { ...process.env };
  if (fs.existsSync(DEFAULT_SECRET_ENV)) {
    for (const raw of fs.readFileSync(DEFAULT_SECRET_ENV, "utf8").split(/\r?\n/)) {
      const line = raw.trim();
      if (!line || line.startsWith("#")) continue;
      const match = line.match(/^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$/);
      if (match && !(match[1] in values)) {
        values[match[1]] = match[2].trim().replace(/^(["'])(.*)\1$/, "$2");
      }
    }
  }
  return values;
}
const secretEnv = loadSecretEnv();
function requireSecret(name) {
  if (!secretEnv[name]) throw new Error(`Missing required environment variable: ${name}`);
  return secretEnv[name];
}
const KEY = requireSecret("SEASIGHT_AGENTARTS_API_KEY");
const AGENT_ID = "8d0e4717-a94a-4d4b-9dc9-256ebb154fc2";
const CUR_RT = "cbc964fd-353b-4cc0-8d41-1ff6d4bf2844";
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  const snap = JSON.parse(fs.readFileSync("C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/vpc2_runtime_snapshot.json", "utf-8"));
  const vd = JSON.parse(snap.runtime.body).version_detail;
  const desc = JSON.parse(snap.runtime.body).description;
  const res = await page.evaluate(async ({ AGENT_ID, CUR_RT, vd, desc, KEY }) => {
    const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
    async function req(u, method, body) {
      const r = await fetch(u, { method, credentials: "include", headers: { "Content-Type": "application/json", "cftk": cftk }, body: body ? JSON.stringify(body) : undefined });
      const t = await r.text().catch(() => "");
      return { status: r.status, body: t.slice(0, 700) };
    }
    const out = {};
    out.del = await req(`/agentarts/v1/core/runtimes/${CUR_RT}`, "DELETE");
    await new Promise(r => setTimeout(r, 30000));
    out.create = await req(`/agentarts/v1/core/runtimes`, "POST", {
      agent_id: AGENT_ID,
      name: "managed-seasight-governance-agent-vpc2",
      description: desc,
      identity_configuration: {
        authorizer_type: "API_KEY",
        authorizer_configuration: { key_auth: { api_keys: [{ api_key_name: "APIKey-seasight-rnx08", api_key: KEY }] } },
      },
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
    for (const name of Object.keys(out)) {
      if (out[name] && typeof out[name] === "object" && "status" in out[name]) {
        out[name] = { status: out[name].status };
      }
    }
    return out;
  }, { AGENT_ID, CUR_RT, vd, desc, KEY });
  console.log(JSON.stringify(res, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", String(e.message).replaceAll(KEY, "<redacted>").slice(0, 300)); process.exit(1); });
