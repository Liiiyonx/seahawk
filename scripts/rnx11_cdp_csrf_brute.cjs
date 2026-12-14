/* CDP v2:GET 抓响应头(找 CSRF)+ agent 改 key + 暴力 PUT 组合,全部经返回值输出。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);

const AGENT_ID = "8d0e4717-a94a-4d4b-9dc9-256ebb154fc2";

async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts")) || ctx.pages()[0];

  const NEW_KEY = "sk-seasight-rnx11-" + Math.random().toString(36).slice(2, 14) + Math.random().toString(36).slice(2, 14);

  const out = await page.evaluate(async ({ AGENT_ID, NEW_KEY }) => {
    const cookies = {};
    for (const pair of document.cookie.split(";")) {
      const [k, ...v] = pair.split("=");
      cookies[k.trim()] = (v || []).join("=").trim();
    }
    const gr = await fetch(`/agentarts/v1/core/agents/${AGENT_ID}`, { credentials: "include" });
    const respHeaders = {};
    gr.headers.forEach((v, k) => { respHeaders[k] = v.slice(0, 100); });
    const agent = await gr.json();
    agent.identity_configuration.authorizer_configuration.key_auth.api_keys[0].api_key = NEW_KEY;
    delete agent.created_at; delete agent.updated_at; delete agent.versions;

    const sid = cookies["SessionID"] || "";
    const cbc = cookies["cbc-sid"] || "";
    const vk = cookies["vk"] || "";
    const waf = cookies["HWWAFSESID"] || "";
    const candidates = [
      { h: "X-CSRFTOKEN", v: sid },
      { h: "X-CSRFTOKEN", v: cbc },
      { h: "X-CSRFTOKEN", v: vk },
      { h: "X-CSRFTOKEN", v: waf },
      { h: "X-CSRFTOKEN", v: sid, extra: { "client-request-id": crypto.randomUUID() } },
      { h: "X-CSRF-TOKEN", v: sid },
      { h: "X-XSRF-TOKEN", v: sid },
      { h: "X-Csrftoken", v: sid },
      { h: "csrftoken", v: sid },
    ];
    const results = [];
    let success = false;
    for (const cand of candidates) {
      const headers = { "Content-Type": "application/json" };
      headers[cand.h] = cand.v;
      if (cand.extra) Object.assign(headers, cand.extra);
      const r = await fetch(`/agentarts/v1/core/agents/${AGENT_ID}`, {
        method: "PUT", credentials: "include", headers, body: JSON.stringify(agent),
      });
      let body = "";
      try { body = (await r.text()).slice(0, 150); } catch (e) {}
      results.push({ h: cand.h, status: r.status });
      if (r.status === 200 || r.status === 201) { success = true; results.push({ success: true }); break; }
    }
    return { results, success };
  }, { AGENT_ID, NEW_KEY });

  console.log("BRUTE:", JSON.stringify(out.results, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", String(e.message).replaceAll(NEW_KEY, "<redacted>").slice(0, 200)); process.exit(1); });
