/* 在运行时列表对 a1 行点"编辑"，打开编辑抽屉并 dump 内容（观察 sandbox 模板状态）。 */
const WS_URL = process.argv[2];
const ROW_TEXT = (process.argv[3] || "").split(",").filter(Boolean).map(c => String.fromCharCode(parseInt(c, 16))).join("");
const expr = `(async () => {
  const rows = [...document.querySelectorAll("tr")].filter(r => r.textContent.includes(${JSON.stringify(ROW_TEXT)}));
  if (!rows.length) return JSON.stringify({ err: "row-not-found" });
  const editBtn = [...rows[0].querySelectorAll("a,button,span")].filter(e => e.textContent.trim() === "编辑")[0];
  if (!editBtn) return JSON.stringify({ err: "edit-btn-not-found", rowHead: rows[0].textContent.slice(0, 120) });
  editBtn.click();
  await new Promise(r => setTimeout(r, 6000));
  const t = document.body.innerText;
  const di = t.indexOf("编辑");
  return JSON.stringify({ url: location.href.slice(-60), drawer: t.slice(t.length > 3000 ? 3000 : 0, 5000).slice(-2600) });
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
      if (v) { const d = JSON.parse(v); console.log("URL:", d.url || d.err); console.log("DRAWER:", String(d.drawer || d.rowHead || "").replace(/\n+/g, " | ").slice(0, 2600)); }
      else console.log("eval:", JSON.stringify(msg.result).slice(0, 200));
      ws.close(); process.exit(0);
    }
  };
  ws.onerror = () => { console.error("WS error"); process.exit(1); };
}
main();
