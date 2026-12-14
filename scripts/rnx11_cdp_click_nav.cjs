const WS_URL = process.argv[2];
const CLICK = (process.argv[3]||"").split(",").filter(Boolean).map(c => String.fromCharCode(parseInt(c,16))).join("");
const expr = `(async () => {
  const word = ${JSON.stringify(CLICK)};
  let els = [...document.querySelectorAll("a,li,span,div,p")].filter(e => e.textContent.trim().includes(word));
  if (!els.length) return JSON.stringify({ err: "not-found:" + word });
  els.sort((a, b) => a.textContent.trim().length - b.textContent.trim().length);
  const el = els[0];
  (el.closest("a") || el.closest("li") || el).click();
  await new Promise(r => setTimeout(r, 9000));
  const t = document.body.innerText;
  const menuEnd = t.indexOf("收起");
  return JSON.stringify({ url: location.href.slice(-80), body: t.slice(menuEnd > 0 ? menuEnd : 3000, (menuEnd > 0 ? menuEnd : 3000) + 3000) });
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
      if (v) { const d = JSON.parse(v); console.log("URL:", d.url || d.err); console.log("BODY:", String(d.body || "").replace(/\n+/g, " | ").slice(0, 2600)); }
      else console.log("eval:", JSON.stringify(msg.result).slice(0, 200));
      ws.close(); process.exit(0);
    }
  };
  ws.onerror = () => { console.error("WS error"); process.exit(1); };
}
main();
