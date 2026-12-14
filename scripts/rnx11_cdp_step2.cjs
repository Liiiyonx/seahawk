/* CDP 步骤2:进 vpc2 详情页,枚举全部交互元素(定位同步部署/API Key 入口)。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);

async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts")) || ctx.pages()[0];
  await page.goto("https://console.huaweicloud.com/agentarts/?region=cn-southwest-2#/home/managed-agents", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(8000);
  // 点 vpc2 名字链接
  const nameLink = page.getByText("seasight-governance-agent-vpc2", { exact: true }).first();
  await nameLink.click();
  await page.waitForTimeout(8000);
  console.log("url:", page.url().slice(0, 120));
  // 枚举全部按钮与链接
  const els = await page.evaluate(() => {
    const items = [];
    for (const el of document.querySelectorAll("button, a, [role=button], .clickable")) {
      const t = (el.innerText || "").trim().slice(0, 50);
      if (t) items.push({ tag: el.tagName, text: t });
    }
    return items.slice(0, 60);
  });
  console.log(JSON.stringify(els, null, 1));
  const text = await page.locator("body").innerText();
  for (const kw of ["CSMS", "API Key Name", "Deploy", "同步", "API key"]) {
    const i = text.indexOf(kw);
    if (i >= 0) console.log(`"${kw}" context:`, text.slice(Math.max(0, i - 60), i + 120).replace(/\n/g, " | "));
  }
  await page.screenshot({ path: "C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/cdp_vpc2_detail.png" });
  await b.close();
}
main().catch(e => { console.error(e.message); process.exit(1); });
