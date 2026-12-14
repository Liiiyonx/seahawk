/* CDP:读 vpc3/vpc2 智能体配置（provider base_url / MCP 绑定 / 最新版本）。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find((p) => p.url().includes("agentarts"));
  if (!page) throw new Error("无 agentarts 标签页");
  const res = await page.evaluate(async () => {
    const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
    const H = { cftk, "Content-Type": "application/json" };
    const ids = {
      vpc2: "8d0e4717-a94a-4d4b-9dc9-256ebb154fc2",
      vpc3: "2e8b6756-77d3-4bf3-bc28-27de7cb3fb39",
    };
    const out = {};
    for (const [name, id] of Object.entries(ids)) {
      try {
        const r = await fetch(`/agentarts/v1/core/agents/${id}`, { credentials: "include", headers: H });
        const t = await r.text();
        let j = null;
        try { j = JSON.parse(t); } catch { j = null; }
        const body = (j && (j.body || j.data || j)) || {};
        const s = JSON.stringify(body);
        out[name] = {
          status: r.status,
          name: body.name,
          latest_version: body.latest_version,
          hasProviderUrl: s.match(/"base_url"\s*:\s*"[^"]*"|"url"\s*:\s*"https?:\/\/[^"]{0,90}/g)?.slice(0, 6) || [],
          hasMcpRef: s.includes("91c76b1e") || s.includes("mcp"),
          snippet: s.slice(0, 0),
        };
        out[name + "_raw_head"] = s.slice(0, 500);
      } catch (e) { out[name] = { err: String(e).slice(0, 120) }; }
    }
    return out;
  });
  console.log(JSON.stringify(res, null, 1).slice(0, 3000));
  await b.close();
}
main().catch((e) => { console.error("ERR:", e.message.slice(0, 200)); process.exit(1); });
