/* CDP:探测 sandbox 模板查询/重置端点(多形状一轮)。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
const RID = "849cc385-1325-4ddc-9946-0afb241ec563";
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  const res = await page.evaluate(async (RID) => {
    const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
    async function req(u, method = "GET", body = null) {
      const r = await fetch(u, { method, credentials: "include", headers: { "Content-Type": "application/json", "cftk": cftk }, body: body ? JSON.stringify(body) : undefined });
      const t = await r.text().catch(() => "");
      return { s: r.status, b: t.slice(0, 220) };
    }
    const out = {};
    out.s1 = await req(`/agentarts/v1/core/runtimes/${RID}/sandbox`);
    out.s2 = await req(`/agentarts/v1/core/runtimes/${RID}/sandboxes`);
    out.s3 = await req(`/agentarts/v1/na/sandboxes`);
    out.s4 = await req(`/agentarts/v1/core/sandboxes`);
    out.s5 = await req(`/agentarts/v1/core/runtimes/${RID}/sandbox-template`);
    out.s6 = await req(`/agentarts/v1/core/runtimes/${RID}/instances`);
    out.s7 = await req(`/agentarts/v1/core/runtimes/${RID}/status`);
    out.s8 = await req(`/agentarts/v1/core/runtimes/${RID}/sessions`);
    return out;
  }, RID);
  console.log(JSON.stringify(res, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 200)); process.exit(1); });
