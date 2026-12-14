/* CDP:侦察 runtime/agent 部署端点。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
const AGENT_ID = "8d0e4717-a94a-4d4b-9dc9-256ebb154fc2";
const RUNTIME_ID = "c6a2916a-e501-41fb-b901-691f9ee874c4";
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  const res = await page.evaluate(async ({ AGENT_ID, RUNTIME_ID }) => {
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
    // runtime 详情
    const rt = await req(`/agentarts/v1/core/runtimes/${RUNTIME_ID}`);
    out.runtime_get = { status: rt.status, body: rt.body.slice(0, 900) };
    // agent 的 runtimes 关联
    const rel = await req(`/agentarts/v1/core/agents/${AGENT_ID}/runtimes`);
    out.agent_runtimes = { status: rel.status, body: rel.body.slice(0, 600) };
    // agent 版本列表
    const vers = await req(`/agentarts/v1/core/agents/${AGENT_ID}/versions`);
    out.agent_versions = { status: vers.status, body: vers.body.slice(0, 700) };
    // runtime 版本列表
    const rvers = await req(`/agentarts/v1/core/runtimes/${RUNTIME_ID}/versions`);
    out.runtime_versions = { status: rvers.status, body: rvers.body.slice(0, 700) };
    return out;
  }, { AGENT_ID, RUNTIME_ID });
  console.log(JSON.stringify(res, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
