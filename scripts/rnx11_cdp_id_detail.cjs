/* CDP:点 vpc2 身份名字进详情页,读 API key 配置区。 */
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
  await page.locator("td", { hasText: "agent-managed-seasight-governance-agent-vpc2" }).first().click();
  await page.waitForTimeout(6000);
  console.log("url:", page.url());
  const text = await page.locator("body").first().innerText();
  console.log("=== text[:1500] ===");
  console.log(text.slice(0, 1500).replace(/\n+/g, " | "));
  for (const kw of ["API Key", "API key", "Secret", "Token", "Credential", "vault", "Vault"]) {
    const i = text.indexOf(kw);
    if (i >= 0) console.log(`[${kw}] ctx:`, JSON.stringify(text.slice(Math.max(0, i - 80), i + 200)));
  }
  await page.screenshot({ path: "C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/cdp_vpc2_id_detail.png", fullPage: false });
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
