/* 枚举全部 runtimes 状态 + vpc2 v12 版本详情（工具/MCP 配置）。 */
const WS_URL = process.argv[2];
const VPC2 = "8d0e4717-a94a-4d4b-9dc9-256ebb154fc2";
const expr = `(async () => {
  const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
  const H = { cftk };
  const out = {};
  const r1 = await fetch("/agentarts/v1/core/runtimes", { credentials: "include", headers: H });
  const j1 = await r1.json();
  out.runtimes = (j1.items || j1.body?.items || []).map((r) => ({
    id: r.id, name: r.name, status: r.status, latest_version: r.latest_version,
    agent_id: r.agent_id || r.agentGatewayId || null, updated: r.updated_at || null,
  }));
  const r2 = await fetch("/agentarts/v1/core/agents/" + ${JSON.stringify(VPC2)} + "/versions", { credentials: "include", headers: H });
  const j2 = await r2.json();
  const versions = j2.items || j2.body?.items || [];
  out.versions = versions.map((v) => ({ v: v.version, created: v.created_at || null }));
  const latest = versions[0];
  if (latest) {
    const vid = latest.version || latest.version_no || "v12";
    const r3 = await fetch("/agentarts/v1/core/agents/" + ${JSON.stringify(VPC2)} + "/versions/" + vid, { credentials: "include", headers: H });
    const t3 = await r3.text();
    out.version_detail_status = r3.status;
    try {
      const j3 = JSON.parse(t3);
      const body = j3.body || j3.data || j3;
      out.version_detail = {
        keys: Object.keys(body).slice(0, 30),
        allowed_tools: body.allowed_tools || null,
        model: body.model || null,
        mcp_fields: Object.keys(body).filter(k => /mcp/i.test(k)),
        has_91c: JSON.stringify(body).includes("91c76b1e"),
      };
    } catch (e) { out.version_detail_err = t3.slice(0, 200); }
  }
  return JSON.stringify(out);
})()`;

function main() {
  const ws = new WebSocket(WS_URL);
  const timer = setTimeout(() => { console.error("TIMEOUT"); process.exit(1); }, 40000);
  ws.onopen = () => {
    ws.send(JSON.stringify({ id: 1, method: "Runtime.enable", params: {} }));
    ws.send(JSON.stringify({ id: 2, method: "Runtime.evaluate", params: { expression: expr, awaitPromise: true, returnByValue: true } }));
  };
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.id === 2) {
      clearTimeout(timer);
      const v = msg.result?.result?.value;
      console.log(v ? JSON.stringify(JSON.parse(v), null, 1).slice(0, 3200) : "eval error: " + JSON.stringify(msg.result).slice(0, 300));
      ws.close(); process.exit(0);
    }
  };
  ws.onerror = () => { console.error("WS error"); process.exit(1); };
}
main();
