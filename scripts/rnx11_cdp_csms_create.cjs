/* CDP:CSMS 重建 workloadidentity-a890309b secret,值=R-NX-11 新 key。 */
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
const SECRET_NAME = "workloadidentity-a890309b";
const PROJECT = "01a0eaa0d6d473d6bb18f46bdd9eaef7";
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agent-identity"));
  const res = await page.evaluate(async ({ KEY, SECRET_NAME, PROJECT }) => {
    const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
    async function req(u, method = "GET", body = null) {
      const headers = { "Content-Type": "application/json", "cftk": cftk };
      const opt = { method, credentials: "include", headers };
      if (body) opt.body = JSON.stringify(body);
      const r = await fetch(u, opt);
      const t = await r.text().catch(() => "");
      return { status: r.status, body: t.slice(0, 700) };
    }
    const out = {};
    // 1) 列表确认现状
    const list = await req(`/dew/v1/${PROJECT}/secrets?limit=100`);
    out.list = { status: list.status, hasTarget: list.body.includes(SECRET_NAME), sample: list.body.slice(0, 300) };
    // 2) 创建
    const create = await req(`/dew/v1/${PROJECT}/secrets`, "POST", {
      secret: {
        name: SECRET_NAME,
        payload: KEY,
        secret_type: "COMMON",
        description: "SeaSight vpc2 inbound API key (R-NX-11 rebuild 2026-11-15)",
      },
    });
    out.create = create;
    for (const name of Object.keys(out)) {
      if (out[name] && typeof out[name] === "object" && "status" in out[name]) {
        out[name] = { status: out[name].status };
      }
    }
    return out;
  }, { KEY, SECRET_NAME, PROJECT });
  console.log(JSON.stringify(res, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", String(e.message).replaceAll(KEY, "<redacted>").slice(0, 300)); process.exit(1); });
