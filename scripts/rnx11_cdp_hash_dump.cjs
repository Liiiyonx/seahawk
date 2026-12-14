const WS_URL = process.argv[2];
const HASH = process.argv[3] || "";
const WAIT = Number(process.argv[4] || 9000);
const expr = `(async () => {
  if (${JSON.stringify(HASH)}) location.hash = ${JSON.stringify(HASH)};
  await new Promise(r => setTimeout(r, ${WAIT}));
  return JSON.stringify({ url: location.href.slice(-80), text: document.body.innerText.slice(0, 3200) });
})()`;
function main() {
  const ws = new WebSocket(WS_URL);
  const timer = setTimeout(() => { console.error("TIMEOUT"); process.exit(1); }, WAIT + 25000);
  ws.onopen = () => {
    ws.send(JSON.stringify({ id: 1, method: "Runtime.enable", params: {} }));
    ws.send(JSON.stringify({ id: 2, method: "Runtime.evaluate", params: { expression: expr, awaitPromise: true, returnByValue: true } }));
  };
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.id === 2) {
      clearTimeout(timer);
      const v = msg.result?.result?.value;
      if (v) { const d = JSON.parse(v); console.log("URL:", d.url); console.log("TEXT:", d.text.replace(/\n+/g, " | ")); }
      else console.log("eval:", JSON.stringify(msg.result).slice(0, 300));
      ws.close(); process.exit(0);
    }
  };
  ws.onerror = () => { console.error("WS error"); process.exit(1); };
}
main();
