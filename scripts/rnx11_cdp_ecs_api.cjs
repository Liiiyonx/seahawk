/* CDP:控制台页面上下文内取 project_id + 探测 ECS 列表 API 代理路径，定位 ecs-6b91。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find((p) => p.url().includes("console.huaweicloud.com"));
  if (!page) throw new Error("无控制台标签页");
  const res = await page.evaluate(async () => {
    const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
    const H = { cftk, "Content-Type": "application/json" };
    const out = { cftk_len: cftk.length };
    try {
      const pr = await fetch(`/agent-identity/rest/iam/v3/projects`, { credentials: "include", headers: H });
      const pj = await pr.json();
      const sw2 = (pj.projects || []).find((p) => p.name === "cn-southwest-2");
      out.project_id = sw2 ? sw2.id : null;
    } catch (e) { out.project_err = String(e).slice(0, 120); }
    const pid = out.project_id;
    const candidates = [
      `/ecs/v1/${pid}/cloudservers/detail?limit=100`,
      `/v1/${pid}/cloudservers/detail?limit=100`,
      `/ecs/v1/${pid}/cloudservers/detail`,
    ];
    out.probes = [];
    for (const path of candidates) {
      try {
        const r = await fetch(path, { credentials: "include", headers: H });
        const t = await r.text();
        out.probes.push({ path: path.slice(0, 70), status: r.status, head: t.slice(0, 120) });
        if (r.status === 200 && t.includes("serverId")) { out.ecs_json = JSON.parse(t); out.working = path; break; }
        if (r.status === 200 && t.includes("ecs-6b91")) { out.ecs_json = JSON.parse(t); out.working = path; break; }
      } catch (e) {
        out.probes.push({ path: path.slice(0, 70), err: String(e).slice(0, 100) });
      }
    }
    if (out.ecs_json) {
      const servers = (out.ecs_json.servers || []).map((s) => ({
        name: s.name, id: s.id, status: s.status, addresses: JSON.stringify(s.addresses || {}),
      }));
      out.servers = servers;
    }
    return out;
  });
  console.log(JSON.stringify(res, null, 1).slice(0, 2500));
  await b.close();
}
main().catch((e) => { console.error("ERR:", e.message.slice(0, 200)); process.exit(1); });
