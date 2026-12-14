/* 点击指定文本元素（unicode 码点传参），dump 后续正文。 */
const WS_URL = process.argv[2];
const CLICK = (process.argv[3] || "").split(",").filter(Boolean).map(c => String.fromCharCode(parseInt(c, 16))).join("");
const expr = `(async () => {
  const word = ${JSON.stringify(CLICK)};
  let els = [...document.querySelectorAll("a,button,li,span,div,p")].filter(e => e.textContent.trim().includes(word));
  if (!els.length) return JSON.stringify({ err: "not-found:" + word });
  els.sort((a, b) => b.textContent.trim().length - a.textContent.trim().length);
  const el = els[0];
  const clickable = el.closest("button") || el.closest("a") || el.closest("li") || el;
  clickable.click();
  await new Promise(r => setTimeout(r, 7000));
  const t = document.body.innerText;
  return JSON.stringify({ url: location.href.slice(-90), len: t.length, tail: t.slice(-2200) });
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
      if (v) { const d = JSON.parse(v); console.log("URL:", d.url || d.err); console.log("TAIL:", String(d.tail || "").replace(/\n+/g, " | ").slice(0, 2200)); }
      else console.log("eval:", JSON.stringify(msg.result).slice(0, 200));
      ws.close(); process.exit(0);
    }
  };
  ws.onerror = () => { console.error("WS error"); process.exit(1); };
}
main();
