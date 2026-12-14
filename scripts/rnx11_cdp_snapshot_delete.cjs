/* CDP:vpc2 配置快照(runtime+agent 全文)→ DELETE runtime。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
const fs = require("fs");
const AGENT_ID = "8d0e4717-a94a-4d4b-9dc9-256ebb154fc2";
const RUNTIME_ID = "c6a2916a-e501-41fb-b901-691f9ee874c4";
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  // 取消创建表单
  await page.evaluate(() => {
    const el = [...document.querySelectorAll("button")].find(e => e.offsetParent && (e.innerText || "").trim() === "取消");
    if (el) { const r = el.getBoundingClientRect(); for (const t of ["mousedown", "mouseup", "click"]) el.dispatchEvent(new MouseEvent(t, { bubbles: true, cancelable: true, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2, view: window })); }
  });
  await page.waitForTimeout(3000);
  const snap = await page.evaluate(async ({ AGENT_ID, RUNTIME_ID }) => {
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
    out.runtime = await req(`/agentarts/v1/core/runtimes/${RUNTIME_ID}`);
    out.agent = await req(`/agentarts/v1/core/agents/${AGENT_ID}`);
    // 版本 v15 详情(runtime 版本)
    out.rver = await req(`/agentarts/v1/core/runtimes/${RUNTIME_ID}/versions`);
    return out;
  }, { AGENT_ID, RUNTIME_ID });
  fs.mkdirSync("C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3", { recursive: true });
  fs.writeFileSync("C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/vpc2_runtime_snapshot.json", JSON.stringify(snap, null, 1));
  const rt = JSON.parse(snap.runtime.body || "{}");
  const ag = JSON.parse(snap.agent.body || "{}");
  console.log("snapshot saved. runtime keys:", Object.keys(rt).join(",").slice(0, 300));
  console.log("agent env count:", (ag.environment_variables || ag.environment || []).length || "n/a");
  // DELETE runtime
  const del = await page.evaluate(async (RUNTIME_ID) => {
    const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
    const r = await fetch(`/agentarts/v1/core/runtimes/${RUNTIME_ID}`, { method: "DELETE", credentials: "include", headers: { "cftk": cftk } });
    return { status: r.status, body: (await r.text().catch(() => "")).slice(0, 300) };
  }, RUNTIME_ID);
  console.log("DELETE:", JSON.stringify(del));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
