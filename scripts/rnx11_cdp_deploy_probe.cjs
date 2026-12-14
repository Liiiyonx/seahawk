/* CDP:探测同步部署端点(多种形状),找可用的部署 API。 */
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
    async function req(u, method = "POST", body = null) {
      const headers = { "Content-Type": "application/json", "cftk": cftk };
      const opt = { method, credentials: "include", headers };
      if (body !== null) opt.body = JSON.stringify(body);
      const r = await fetch(u, opt);
      const t = await r.text().catch(() => "");
      return { status: r.status, body: t.slice(0, 350) };
    }
    const out = {};
    // 只读探测:405 = 存在但方法错;404 = 路径不存在
    out.probe_put_runtime = await req(`/agentarts/v1/core/runtimes/${RUNTIME_ID}/deploy`, "PUT", {});
    out.probe_post_rt_deploy = await req(`/agentarts/v1/core/runtimes/${RUNTIME_ID}/deploy`, "POST", {});
    out.probe_post_rt_sync = await req(`/agentarts/v1/core/runtimes/${RUNTIME_ID}/sync`, "POST", {});
    out.probe_post_rt_upgrade = await req(`/agentarts/v1/core/runtimes/${RUNTIME_ID}/upgrade`, "POST", {});
    out.probe_post_rt_publish = await req(`/agentarts/v1/core/runtimes/${RUNTIME_ID}/publish`, "POST", {});
    out.probe_post_agent_deploy = await req(`/agentarts/v1/core/agents/${AGENT_ID}/deploy`, "POST", {});
    out.probe_post_agent_publish = await req(`/agentarts/v1/core/agents/${AGENT_ID}/publish`, "POST", {});
    out.probe_post_rt_versions = await req(`/agentarts/v1/core/runtimes/${RUNTIME_ID}/versions`, "POST", null);
    return out;
  }, { AGENT_ID, RUNTIME_ID });
  console.log(JSON.stringify(res, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
