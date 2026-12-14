/* CDP:runtime 编辑表单——完整枚举 Inbound Identity Authentication 区控件。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts"));
  // Inbound 区元素:找含该标题的容器,列出其中所有可交互控件
  const probe = await page.evaluate(() => {
    const out = [];
    const all = [...document.querySelectorAll("*")];
    const hdr = all.find(e => e.children.length === 0 && (e.innerText || "").trim() === "Inbound Identity Authentication");
    if (!hdr) return { err: "header not found" };
    // 向上找到共同容器(往下找 800px 内的控件)—— 用 header 的父级链上最大容器
    let cont = hdr.parentElement;
    for (let i = 0; i < 6 && cont; i++) {
      if ((cont.innerText || "").includes("Observability")) break;
      cont = cont.parentElement;
    }
    const controls = [...cont.querySelectorAll("input, select, textarea, [role=combobox], [role=listbox], [class*=select], [class*=dropdown], button")].map(e => ({
      tag: e.tagName.toLowerCase(), type: e.type || "", role: e.getAttribute("role") || "",
      id: e.id || "", cls: (e.className || "").toString().slice(0, 50),
      text: (e.innerText || "").trim().slice(0, 60), val: (e.value || "").slice(0, 40), visible: !!e.offsetParent,
    }));
    out.push({ containerText: (cont.innerText || "").slice(0, 600), controls });
    return out;
  });
  console.log(JSON.stringify(probe, null, 1).slice(0, 4000));
  // 全表单 select 与自定义下拉
  const sels = await page.evaluate(() => {
    const s = [...document.querySelectorAll("select")].map(e => ({
      id: e.id, opts: [...e.options].map(o => o.text).slice(0, 8), visible: !!e.offsetParent,
    }));
    const combos = [...document.querySelectorAll("[role=combobox]")].map(e => ({
      id: e.id, text: (e.innerText || "").trim().slice(0, 40), visible: !!e.offsetParent,
    }));
    return { selects: s, combos };
  });
  console.log("selects/combos:", JSON.stringify(sels, null, 1).slice(0, 1500));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
