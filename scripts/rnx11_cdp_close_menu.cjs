const WS_URL = process.argv[2];
const expr = `(async () => {
  document.activeElement && document.activeElement.blur();
  document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", bubbles: true }));
  document.body.click();
  await new Promise(r => setTimeout(r, 1500));
  document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", bubbles: true }));
  await new Promise(r => setTimeout(r, 2500));
  const t = document.body.innerText;
  return JSON.stringify({ url: location.href.slice(-70), len: t.length,
    hasOverview: /智能体|运行时|总览|Overview/i.test(t),
    head: t.slice(0, 1200) });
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
      if (v) { const d = JSON.parse(v); console.log("URL:", d.url, "| hasOverview:", d.hasOverview, "| len:", d.len); console.log("TEXT:", d.head.replace(/\n+/g, " | ")); }
      else console.log("eval:", JSON.stringify(msg.result).slice(0, 200));
      ws.close(); process.exit(0);
    }
  };
  ws.onerror = () => { console.error("WS error"); process.exit(1); };
}
main();
