/* CDP:批量探测 AgentArts API 路径（MCP 资产/版本详情/工具配置）。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find((p) => p.url().includes("agentarts"));
  if (!page) throw new Error("无 agentarts 标签页");
  const VPC2 = "8d0e4717-a94a-4d4b-9dc9-256ebb154fc2";
  const res = await page.evaluate(async (VPC2) => {
    const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
    const H = { cftk };
    const paths = [
      "/agentarts/v1/core/mcp-instances",
      "/agentarts/v1/mcp-instances",
      "/agentarts/v1/studio/mcp-instances",
      "/agentarts/v1/core/agents/" + VPC2 + "/versions",
      "/agentarts/v1/core/agents/" + VPC2 + "/tools",
      "/agentarts/v1/core/agents/" + VPC2 + "/mcp-instances",
      "/agentarts/v1/core/runtimes?agent_id=" + VPC2,
      "/agentarts/v1/core/runtimes",
    ];
    const out = [];
    for (const p of paths) {
      try {
        const r = await fetch(p, { credentials: "include", headers: H });
        const t = await r.text();
        out.push({ p: p.slice(-60), status: r.status, head: t.slice(0, 160).replace(/\s+/g, " ") });
      } catch (e) {
        out.push({ p: p.slice(-60), err: String(e).slice(0, 80) });
      }
    }
    return out;
  }, VPC2);
  for (const r of res) console.log(JSON.stringify(r).slice(0, 260));
  await b.close();
}
main().catch((e) => { console.error("ERR:", e.message.slice(0, 200)); process.exit(1); });
