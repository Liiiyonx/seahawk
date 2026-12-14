/* CDP:拦截 Save as new version 请求,注入新 api_key 到 body,放行。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);

const NEW_KEY = "sk-seasight-rnx11-" + Math.random().toString(36).slice(2, 14) + Math.random().toString(36).slice(2, 14);

async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agentarts")) || ctx.pages()[0];

  const captured = [];
  await page.route("**/agentarts/**", async route => {
    const req = route.request();
    if (["POST", "PUT", "PATCH"].includes(req.method())) {
      const body = req.postData() || "";
      let modified = null;
      if (body && body.includes("identity_configuration")) {
        try {
          const j = JSON.parse(body);
          const cfg = j.identity_configuration || (j.agent && j.agent.identity_configuration);
          if (cfg) {
            const target = cfg.authorizer_configuration.key_auth.api_keys[0];
            target.api_key = NEW_KEY;
            modified = JSON.stringify(j);
          }
        } catch (e) {}
      }
      captured.push({ method: req.method(), had_identity: !!(body && body.includes("identity_configuration")), modified: !!modified });
      if (modified) {
        await route.continue({ postData: modified });
        return;
      }
    }
    route.continue();
  });

  // 进 Edit 页并点 Save as new version
  await page.goto("https://console.huaweicloud.com/agentarts/?region=cn-southwest-2#/home/managed-agents/agent/edit?id=8d0e4717-a94a-4d4b-9dc9-256ebb154fc2", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(9000);
  const saveBtn = page.getByText("Save as new version", { exact: false }).first();
  await saveBtn.click({ timeout: 15000 });
  await page.waitForTimeout(6000);
  // 保存确认对话框可能有确认按钮——截图看
  await page.screenshot({ path: "C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/cdp_save_dialog.png" });
  const dialogBtns = await page.evaluate(() => {
    return Array.from(document.querySelectorAll("button")).filter(x => {
      const r = x.getBoundingClientRect();
      return r.width > 0 && r.top > 300 && r.top < 900;
    }).map(x => (x.innerText || "").trim().slice(0, 30)).filter(Boolean);
  });
  console.log("dialog buttons:", JSON.stringify(dialogBtns));
  console.log("captured:", JSON.stringify(captured, null, 1));

  await b.close();
}
main().catch(e => { console.error("ERR:", String(e.message).replaceAll(NEW_KEY, "<redacted>").slice(0, 300)); process.exit(1); });
