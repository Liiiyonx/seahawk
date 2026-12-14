/* 直接对 agentarts 标签页的 page-level ws 发 CDP Runtime.evaluate（绕开浏览器级握手）。 */
const WS_URL = process.argv[2];
const VPC2 = "8d0e4717-a94a-4d4b-9dc9-256ebb154fc2";
const expr = `(async () => {
  const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
  const H = { cftk };
  const paths = [
    "/agentarts/v1/core/mcp-instances",
    "/agentarts/v1/mcp-instances",
    "/agentarts/v1/core/agents/${VPC2}/versions",
    "/agentarts/v1/core/agents/${VPC2}/tools",
    "/agentarts/v1/core/runtimes",
  ];
  const out = [];
  for (const p of paths) {
    try {
      const r = await fetch(p, { credentials: "include", headers: H });
      const t = await r.text();
      out.push({ p: p.slice(-55), status: r.status, head: t.slice(0, 140).replace(/\s+/g, " ") });
    } catch (e) { out.push({ p: p.slice(-55), err: String(e).slice(0, 70) }); }
  }
  return JSON.stringify(out);
})()`;

function main() {
  const ws = new WebSocket(WS_URL);
  let id = 0;
  const timer = setTimeout(() => { console.error("TIMEOUT"); process.exit(1); }, 30000);
  ws.onopen = () => {
    ws.send(JSON.stringify({ id: ++id, method: "Runtime.enable", params: {} }));
    ws.send(JSON.stringify({
      id: ++id,
      method: "Runtime.evaluate",
      params: { expression: expr, awaitPromise: true, returnByValue: true },
    }));
  };
  const messages = {};
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.id === 2) {
      clearTimeout(timer);
      const v = msg.result?.result?.value;
      if (v) {
        for (const r of JSON.parse(v)) console.log(JSON.stringify(r).slice(0, 240));
      } else {
        console.log("eval error:", JSON.stringify(msg.result).slice(0, 300));
      }
      ws.close();
      process.exit(0);
    }
  };
  ws.onerror = (e) => { console.error("WS error"); process.exit(1); };
}
main();
