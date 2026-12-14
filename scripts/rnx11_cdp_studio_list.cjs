/* CDP:探 studio/agent 列表页,找 vpc2 agent 与部署入口。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  let page = ctx.pages().find(p => p.url().includes("agentarts"));
  if (!page) page = await ctx.newPage();
  for (const route of ["#/home/studio/list", "#/home/studio", "#/home/my-assets/agent", "#/home/assets/agent"]) {
    await page.goto("https://console.huaweicloud.com/agentarts/?region=cn-southwest-2" + route, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(7000);
    const url = page.url();
    const text = await page.locator("body").first().innerText();
    const hasVpc2 = text.includes("vpc2");
    console.log(`route=${route} -> final=${url.slice(-55)} hasVpc2=${hasVpc2}`);
    if (hasVpc2) {
      // 输出含 vpc2 的上下文
      const i = text.indexOf("vpc2");
      console.log("ctx:", JSON.stringify(text.slice(Math.max(0, i - 300), i + 300)));
      break;
    }
  }
  await page.screenshot({ path: "C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/cdp_studio_list.png" });
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
