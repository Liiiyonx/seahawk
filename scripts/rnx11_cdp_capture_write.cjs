/* CDP:route 捕获写请求头结构 + 触发 description 编辑。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);

async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts")) || ctx.pages()[0];
  const captured = [];
  await page.route("**/v1/**", route => {
    const req = route.request();
    if (["POST", "PUT", "PATCH", "DELETE"].includes(req.method())) {
      captured.push({
        method: req.method(), url: req.url().slice(-80),
        headers: Object.fromEntries(Object.entries(req.headers()).filter(([k]) =>
          /csrf|token|session|auth|client|locale/i.test(k))),
      });
    }
    route.continue();
  });

  // 触发 description 编辑:找 Description 区的铅笔/编辑按钮
  const pencil = page.locator('[class*="edit"], [class*="pencil"], [title*="dit"]').first();
  await pencil.click({ timeout: 5000 }).catch(e => console.log("pencil click:", e.message.slice(0, 80)));
  await page.waitForTimeout(1500);
  const shot = await page.screenshot({ path: "C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/cdp_desc_edit.png" });
  console.log("captured:", JSON.stringify(captured, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 200)); process.exit(1); });
