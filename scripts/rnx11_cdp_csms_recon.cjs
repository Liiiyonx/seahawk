/* CDP:拿 project_id + 探测 CSMS(DEW)secret 列表端点形状。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agent-identity"));
  const res = await page.evaluate(async () => {
    const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
    async function req(u, method = "GET", body = null) {
      const headers = { "Content-Type": "application/json", "cftk": cftk };
      const opt = { method, credentials: "include", headers };
      if (body) opt.body = JSON.stringify(body);
      const r = await fetch(u, opt);
      const t = await r.text().catch(() => "");
      return { status: r.status, body: t.slice(0, 500) };
    }
    const out = {};
    // projects
    const pr = await req(`/agent-identity/rest/iam/v3/projects`);
    out.projects = pr;
    // CSMS 列表端点形状探测(console 代理 vs 直连)
    out.dew_proxy1 = await req(`/dew/v1/xx/secrets`);
    out.dew_proxy2 = await req(`/dew/rest/v1/xx/secrets`);
    return out;
  });
  // projects 里找 cn-southwest-2
  try {
    const pj = JSON.parse(res.projects.body);
    const sw2 = (pj.projects || []).find(p => p.region_id === "cn-southwest-2");
    res.project_id_sw2 = sw2 ? sw2.id : null;
    delete res.projects;
  } catch (e) {}
  console.log(JSON.stringify(res, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
