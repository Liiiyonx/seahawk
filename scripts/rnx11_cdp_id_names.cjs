/* CDP:读 Workload Identity 列表每行完整名字+认证类型,找 vpc2 相关身份。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("huaweicloud")) || ctx.pages()[0];
  if (!page.url().includes("workloadIdentity")) {
    await page.goto("https://console.huaweicloud.com/agent-identity/?region=cn-southwest-2#/workloadIdentity/list", { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(8000);
  }
  const rows = await page.evaluate(() => {
    const out = [];
    document.querySelectorAll("tr").forEach(tr => {
      const tds = [...tr.querySelectorAll("td")];
      if (tds.length >= 3) {
        const name = (tds[0].innerText || "").trim();
        const auth = (tds[1].innerText || "").trim();
        const urn = (tds[2].innerText || "").trim();
        const link = tds[0].querySelector("a, span[title], .link");
        const title = link ? (link.getAttribute("title") || link.innerText) : null;
        if (name && name !== "Identity Name") out.push({ name, title, auth, urn: urn.slice(0, 60) });
      }
    });
    return out;
  });
  console.log(JSON.stringify(rows, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 200)); process.exit(1); });
