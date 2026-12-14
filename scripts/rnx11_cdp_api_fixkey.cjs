/* CDP:1) GET agent 详情 2) 填入新 api_key 3) PUT 回写 4) 探测部署端点 5) 读回验证。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);

const NEW_KEY = "sk-seasight-rnx11-" + Math.random().toString(36).slice(2, 14) + Math.random().toString(36).slice(2, 14);
const AGENT_ID = "8d0e4717-a94a-4d4b-9dc9-256ebb154fc2";

async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts")) || ctx.pages()[0];

  const res = await page.evaluate(async ({ AGENT_ID, NEW_KEY }) => {
    async function req(u, method = "GET", body = null) {
      const cookies = document.cookie;
      const m = cookies.match(/(?:^|;\s*)([A-Za-z-]*CSRFTOKEN[a-zA-Z-]*)=([^;]+)/);
      const csrf = m ? m[2] : (window.CSRF_TOKEN || "");
      const headers = { "Content-Type": "application/json" };
      if (csrf) headers["X-CSRFTOKEN"] = csrf;
      const opt = { method, credentials: "include", headers };
      if (body) opt.body = JSON.stringify(body);
      const r = await fetch(u, opt);
      let t = "";
      try { t = await r.text(); } catch (e) {}
      return { status: r.status, body: t };
    }
    const out = {};
    const cur = await req(`/agentarts/v1/core/agents/${AGENT_ID}`);
    let agent;
    try { agent = JSON.parse(cur.body); } catch (e) { return { get_error: cur.status }; }
    if (!agent.identity_configuration) return { no_identity: true };
    agent.identity_configuration.authorizer_configuration.key_auth.api_keys[0].api_key = NEW_KEY;
    for (const m of ["PUT", "PATCH"]) {
      const r = await req(`/agentarts/v1/core/agents/${AGENT_ID}`, m, agent);
      out[`update_${m}`] = { status: r.status };
      if (r.status === 200) break;
    }
    const back = await req(`/agentarts/v1/core/agents/${AGENT_ID}`);
    try {
      const j = JSON.parse(back.body);
      out.key_matches = j.identity_configuration.authorizer_configuration.key_auth.api_keys[0].api_key === NEW_KEY;
    } catch (e) { out.key_matches = false; }
    return out;
  }, { AGENT_ID, NEW_KEY });
  console.log(JSON.stringify(res, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", String(e.message).replaceAll(NEW_KEY, "<redacted>").slice(0, 200)); process.exit(1); });
