/* page-level CDP：导航到指定 hash 并 dump 正文（通用 runner）。
 * 用法: node scripts/rnx11_cdp_nav_dump.cjs <pageWsUrl> <hash> [waitMs] [clickText]
 */
const WS_URL = process.argv[2];
const HASH = process.argv[3] || "";
const WAIT = Number(process.argv[4] || 9000);
const CLICK_TEXT = process.argv[5] || "";
function main() {
  const ws = new WebSocket(WS_URL);
  const timer = setTimeout(() => { console.error("TIMEOUT"); process.exit(1); }, WAIT + 30000);
  let id = 0;
  const send = (method, params) => ws.send(JSON.stringify({ id: ++id, method, params }));
  ws.onopen = () => {
    send("Runtime.enable", {});
    (async () => {
      if (HASH) {
        send("Runtime.evaluate", { awaitPromise: true, returnByValue: true,
          params: { expression: `location.hash = ${JSON.stringify(HASH)}; "nav-ok"` } });
        await new Promise((r) => setTimeout(r, 1500));
      }
      if (CLICK_TEXT) {
        const r = await new Promise((resolve) => {
          const cbId = ++id;
          ws.send(JSON.stringify({ id: cbId, method: "Runtime.evaluate", params: {
            awaitPromise: true, returnByValue: true,
            expression: `(async () => {
              const els = [...document.querySelectorAll("a,li,span,button,div")].filter(e => e.childElementCount <= 1 && e.textContent.trim() === ${JSON.stringify(CLICK_TEXT)});
              if (!els.length) return "no-el:" + ${JSON.stringify(CLICK_TEXT)};
              (els[0].closest("a") || els[0].closest("li") || els[0]).click();
              return "clicked";
            })()` } }));
          const onMsg = (ev) => {
            const m = JSON.parse(ev.data);
            if (m.id === cbId) { ws.removeEventListener("message", onMsg); resolve(m.result?.result?.value || "eval-err"); }
          };
          ws.addEventListener("message", onMsg);
        });
        console.log("click:", CLICK_TEXT, "->", String(r).slice(0, 40));
      }
      await new Promise((r) => setTimeout(r, WAIT));
      send("Runtime.evaluate", { returnByValue: true, params: { expression: `
        JSON.stringify({ url: location.href.slice(-70), text: document.body.innerText.slice(0, 3000) })` } });
    })();
  };
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.result && msg.result.result && msg.result.result.value && String(msg.result.result.value).startsWith("{\"url")) {
      clearTimeout(timer);
      const d = JSON.parse(msg.result.result.value);
      console.log("URL:", d.url);
      console.log("TEXT:", d.text.replace(/\n+/g, " | ").slice(0, 2600));
      ws.close(); process.exit(0);
    }
  };
  ws.onerror = () => { console.error("WS error"); process.exit(1); };
}
main();
