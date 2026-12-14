/* CDP:枚举 secret payload 格式,找到 Identity 服务认可的格式。 */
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
const NAME = "workloadidentity-a890309b";
const PROJECT = "01a0eaa0d6d473d6bb18f46bdd9eaef7";
const ID = "agent-managed-seasight-governance-agent-vpc2";
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agent-identity"));
  const res = await page.evaluate(async ({ KEY, NAME, PROJECT, ID }) => {
    const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
    async function req(u, method, body) {
      const r = await fetch(u, { method, credentials: "include", headers: { "Content-Type": "application/json", "cftk": cftk }, body: body ? JSON.stringify(body) : undefined });
      const t = await r.text().catch(() => "");
      return { status: r.status, body: t.slice(0, 400) };
    }
    const b64k = btoa(KEY);
    const b64j = btoa(JSON.stringify({ api_key: KEY }));
    const out = {};
    // 候选1: base64(key)
    out.u1 = await req(`/dew/v1/${PROJECT}/secrets/${NAME}`, "PUT", { secret_string: b64k });
    out.c1 = await req(`/agent-identity/rest/v1/workload-identities/${ID}/authorizer-configuration`);
    // 候选2: JSON 明文
    out.u2 = await req(`/dew/v1/${PROJECT}/secrets/${NAME}`, "PUT", { secret_string: JSON.stringify({ api_key: KEY }) });
    out.c2 = await req(`/agent-identity/rest/v1/workload-identities/${ID}/authorizer-configuration`);
    // 候选3: base64(JSON)
    out.u3 = await req(`/dew/v1/${PROJECT}/secrets/${NAME}`, "PUT", { secret_string: b64j });
    out.c3 = await req(`/agent-identity/rest/v1/workload-identities/${ID}/authorizer-configuration`);
    for (const name of Object.keys(out)) {
      if (out[name] && typeof out[name] === "object" && "status" in out[name]) {
        out[name] = { status: out[name].status };
      }
    }
    return out;
  }, { KEY, NAME, PROJECT, ID });
  console.log(JSON.stringify(res, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", String(e.message).replaceAll(KEY, "<redacted>").slice(0, 300)); process.exit(1); });
