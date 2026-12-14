const WS_URL = process.argv[2];
const START = process.argv[3] || "3200";
const expr = `(async () => {
  const t = document.body.innerText;
  return JSON.stringify({ len: t.length, tail: t.slice(${START}) });
})()`;
function main() {
  const ws = new WebSocket(WS_URL);
  const timer = setTimeout(() => { console.error("TIMEOUT"); process.exit(1); }, 20000);
  ws.onopen = () => {
    ws.send(JSON.stringify({ id: 1, method: "Runtime.enable", params: {} }));
    ws.send(JSON.stringify({ id: 2, method: "Runtime.evaluate", params: { expression: expr, awaitPromise: true, returnByValue: true } }));
  };
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.id === 2) {
      clearTimeout(timer);
      const v = msg.result?.result?.value;
      if (v) { const d = JSON.parse(v); console.log("len:", d.len); console.log("TAIL:", d.tail.slice(0, 2400).replace(/\n+/g, " | ")); }
      else console.log("eval:", JSON.stringify(msg.result).slice(0, 200));
      ws.close(); process.exit(0);
    }
  };
  ws.onerror = () => { console.error("WS error"); process.exit(1); };
}
main();
