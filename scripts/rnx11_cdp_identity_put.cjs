/* CDP:PUT workload-identity 更新 authorizer_configuration(key 名+值)。 */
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
const NAME = "agent-managed-seasight-governance-agent-vpc2";
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agent-identity"));
  const res = await page.evaluate(async ({ KEY, NAME }) => {
    const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
    async function req(u, method, body) {
      const r = await fetch(u, { method, credentials: "include", headers: { "Content-Type": "application/json", "cftk": cftk }, body: body ? JSON.stringify(body) : undefined });
      const t = await r.text().catch(() => "");
      return { status: r.status, body: t.slice(0, 800) };
    }
    const base = `/agent-identity/rest/v1/workload-identities`;
    const out = {};
    out.put = await req(`${base}/${NAME}`, "PUT", {
      name: NAME,
      authorizer_type: "API_KEY",
      authorizer_configuration: {
        key_auth: { api_keys: [{ api_key_name: "APIKey-seasight-rnx08", api_key: KEY }] },
      },
    });
    // 验证
    out.cfg = await req(`${base}/${NAME}/authorizer-configuration`);
    for (const name of Object.keys(out)) {
      if (out[name] && typeof out[name] === "object" && "status" in out[name]) {
        out[name] = { status: out[name].status };
      }
    }
    return out;
  }, { KEY, NAME });
  console.log(JSON.stringify(res, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", String(e.message).replaceAll(KEY, "<redacted>").slice(0, 300)); process.exit(1); });
