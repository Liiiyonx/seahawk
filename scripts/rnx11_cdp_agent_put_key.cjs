/* CDP:PUT 更新 vpc2 agent 的 API key(修复空值),读回验证。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
const AGENT_ID = "8d0e4717-a94a-4d4b-9dc9-256ebb154fc2";
function genKey() {
  const chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-";
  let s = "zwcdl";
  for (let i = 0; i < 38; i++) s += chars[Math.floor(Math.random() * chars.length)];
  return s;
}
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  const NEW_KEY = genKey();
  const res = await page.evaluate(async ({ AGENT_ID, NEW_KEY }) => {
    const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
    async function req(u, method = "GET", body = null) {
      const headers = { "Content-Type": "application/json", "cftk": cftk };
      const opt = { method, credentials: "include", headers };
      if (body) opt.body = JSON.stringify(body);
      const r = await fetch(u, opt);
      const t = await r.text().catch(() => "");
      return { status: r.status, body: t };
    }
    const out = {}
    const cur = await req(`/agentarts/v1/core/agents/${AGENT_ID}`);
    if (cur.status !== 200) return { get_fail: cur.status };
    const agent = JSON.parse(cur.body);
    const apiKeys = agent.identity_configuration?.authorizer_configuration?.key_auth?.api_keys;
    if (!apiKeys || !apiKeys.length) return { no_api_keys: true };
    const oldName = apiKeys[0].api_key_name;
    apiKeys[0].api_key = NEW_KEY;
    // PUT 完整对象
    for (const m of ["PUT", "PATCH"]) {
      const r = await req(`/agentarts/v1/core/agents/${AGENT_ID}`, m, agent);
      out[`update_${m}`] = { status: r.status };
      if (r.status === 200 || r.status === 201) break;
    }
    // 读回验证
    const back = await req(`/agentarts/v1/core/agents/${AGENT_ID}`);
    try {
      const j = JSON.parse(back.body);
      const k = j.identity_configuration?.authorizer_configuration?.key_auth?.api_keys?.[0];
      out.after = { matches: k?.api_key === NEW_KEY };
    } catch (e) { out.after = "parse-fail"; }
    return out;
  }, { AGENT_ID, NEW_KEY });
  console.log(JSON.stringify(res, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", String(e.message).replaceAll(NEW_KEY, "<redacted>").slice(0, 300)); process.exit(1); });
