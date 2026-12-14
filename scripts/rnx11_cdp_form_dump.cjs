const WS_URL = process.argv[2];
const expr = `(async () => {
  await new Promise(r => setTimeout(r, 3000));
  const t = document.body.innerText;
  const navEnd = t.indexOf("收起");
  const form = navEnd > 0 ? t.slice(navEnd + 2) : t;
  return JSON.stringify({ url: location.href.slice(-70), form: form.slice(0, 3200) });
})()`;
function main() {
  const ws = new WebSocket(WS_URL);
  const timer = setTimeout(() => { console.error("TIMEOUT"); process.exit(1); }, 25000);
  ws.onopen = () => {
    ws.send(JSON.stringify({ id: 1, method: "Runtime.enable", params: {} }));
    ws.send(JSON.stringify({ id: 2, method: "Runtime.evaluate", params: { expression: expr, awaitPromise: true, returnByValue: true } }));
  };
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.id === 2) {
      clearTimeout(timer);
      const v = msg.result?.result?.value;
      if (v) { const d = JSON.parse(v); console.log("URL:", d.url); console.log("FORM:", d.form.replace(/\n+/g, " | ").slice(0, 3200)); }
      else console.log("eval:", JSON.stringify(msg.result).slice(0, 200));
      ws.close(); process.exit(0);
    }
  };
  ws.onerror = () => { console.error("WS error"); process.exit(1); };
}
main();
