const WS_URL = process.argv[2];
const expr = `(async () => {
  const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
  const H = { cftk };
  const ids = { vpc2: "849cc385-1325-4ddc-9946-0afb241ec563", a1: "2942d994-29fa-4f06-9290-9f023762762e" };
  const out = {};
  for (const [name, id] of Object.entries(ids)) {
    try {
      const r = await fetch("/agentarts/v1/core/runtimes/" + id, { credentials: "include", headers: H });
      const t = await r.text();
      const j = JSON.parse(t);
      const body = j.body || j.data || j;
      const s = JSON.stringify(body);
      out[name] = {
        status: r.status,
        runtime_status: body.status,
        latest_version: body.latest_version,
        keys: Object.keys(body).slice(0, 40),
        sandbox_mentions: (s.match(/"sandbox[^"]*"/g) || []).slice(0, 6),
        instance_status: (s.match(/"instance[^"]*"[:\s]*"[^"]*"/g) || []).slice(0, 6),
        na_mentions: (s.match(/"na_[^"]*"|"NA\.[0-9]+[^"]*"/g) || []).slice(0, 4),
      };
    } catch (e) { out[name] = { err: String(e).slice(0, 100) }; }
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
      console.log(v ? JSON.stringify(JSON.parse(v), null, 1).slice(0, 2600) : "eval err: " + JSON.stringify(msg.result).slice(0, 200));
      ws.close(); process.exit(0);
    }
  };
  ws.onerror = () => { console.error("WS error"); process.exit(1); };
}
main();
