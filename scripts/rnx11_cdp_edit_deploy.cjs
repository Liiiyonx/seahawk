/* CDP:点 vpc2 行"编辑"→ 填 versionName v13 → 保存(同步部署)。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  // hook(保险重装)
  await page.evaluate(() => {
    if (window.__hookInstalled) return;
    window.__hookInstalled = true;
    window.__hooklog = [];
    const of = window.fetch;
    window.fetch = async function (input, init) {
      const method = (init && init.method) || (input instanceof Request ? input.method : "GET") || "GET";
      const url = typeof input === "string" ? input : (input && input.url) || "";
      if (!/^(GET|HEAD|OPTIONS)$/.test(method)) {
        window.__hooklog.push({ t: Date.now(), method, url: String(url).slice(0, 220), body: (init && init.body ? String(init.body).slice(0, 1200) : null) });
      }
      return of.apply(this, arguments);
    };
  });
  // 点编辑
  const c1 = await page.evaluate(() => {
    const rows = [...document.querySelectorAll("tr")];
    const row = rows.find(r => (r.innerText || "").includes("c6a2916a"));
    if (!row) return "row not found";
    const el = [...row.querySelectorAll("*")].find(e => (e.innerText || "").trim() === "编辑" && e.children.length === 0);
    if (!el) return "编辑 not found";
    const r = el.getBoundingClientRect();
    if (r.width === 0) return "编辑 invisible";
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    for (const type of ["mouseover", "mousedown", "mouseup", "click"]) {
      el.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, clientX: cx, clientY: cy, view: window }));
    }
    return "clicked 编辑 at " + Math.round(cx) + "," + Math.round(cy);
  });
  console.log(c1);
  await page.waitForTimeout(6000);
  // 检查表单出现(versionName 输入框)
  const form = await page.evaluate(() => {
    const inp = document.querySelector("#versionName");
    const inputs = [...document.querySelectorAll("input")].filter(e => e.offsetParent).length;
    const btns = [...document.querySelectorAll("button")].filter(e => e.offsetParent && (e.innerText || "").trim()).map(e => (e.innerText || "").trim());
    return { versionName: !!inp, inputCount: inputs, btns: [...new Set(btns)].slice(0, 20) };
  });
  console.log("form:", JSON.stringify(form));
  if (!form.versionName) { console.log("no versionName input — abort"); await b.close(); return; }
  // 填 versionName
  const filled = await page.evaluate(() => {
    const inp = document.querySelector("#versionName");
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
    setter.call(inp, "v13");
    inp.dispatchEvent(new Event("input", { bubbles: true }));
    inp.dispatchEvent(new Event("change", { bubbles: true }));
    return inp.value;
  });
  console.log("versionName filled:", filled);
  await page.waitForTimeout(1500);
  // 找保存按钮(确定/保存/更新)
  const saved = await page.evaluate(() => {
    const btns = [...document.querySelectorAll("button")].filter(e => e.offsetParent);
    const el = btns.find(e => ["确定", "保存", "更新", "立即创建", "提交"].includes((e.innerText || "").trim()));
    if (!el) return "no save button";
    const r = el.getBoundingClientRect();
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    for (const type of ["mousedown", "mouseup", "click"]) {
      el.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, clientX: cx, clientY: cy, view: window }));
    }
    return "clicked save: " + (el.innerText || "").trim();
  });
  console.log(saved);
  await page.waitForTimeout(6000);
  // hooklog
  const log = await page.evaluate(() => (window.__hooklog || []).slice(-10));
  console.log("hooklog:", JSON.stringify(log, null, 1).slice(0, 2500));
  await page.screenshot({ path: "C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/cdp_edit_saved.png" }).catch(() => {});
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
