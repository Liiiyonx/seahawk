/* CDP:读 vpc3 agent(2e8b6756)完整配置。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
const fs = require("fs");
const AGENT_ID = "2e8b6756-77d3-4bf3-bc28-27de7cb3fb39";
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  const res = await page.evaluate(async (AGENT_ID) => {
    const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
    const r = await fetch(`/agentarts/v1/core/agents/${AGENT_ID}`, { credentials: "include", headers: { cftk } });
    return { status: r.status, body: await r.text() };
  }, AGENT_ID);
  fs.writeFileSync("C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/vpc3_agent_snapshot.json", JSON.stringify(res, null, 1));
  const j = JSON.parse(res.body);
  console.log("status:", res.status, "name:", j.name, "keys:", Object.keys(j).join(","));
  console.log("mcp-ish:", JSON.stringify(j).match(/.{0,120}(mcp|Mcp|MCP)[^"]{0,200}/g)?.slice(0, 6));
  console.log("trycloudflare:", (JSON.stringify(j).match(/https:\/\/[a-z-]+\.trycloudflare\.com[^\"]*/g) || []).slice(0, 5));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
