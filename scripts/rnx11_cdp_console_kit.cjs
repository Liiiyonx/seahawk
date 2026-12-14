/* R-NX-11 控制台接管套件：连接 9222 CDP，找到华为云控制台标签页，执行分步动作。
 * 用法:
 *   node scripts/rnx11_cdp_console_kit.cjs state      # 当前页面状态+登录判定+截图
 *   node scripts/rnx11_cdp_console_kit.cjs ecs        # ECS 列表页开机 ecs-6b91（先 state 确认）
 *   node scripts/rnx11_cdp_console_kit.cjs swr        # SWR 命名空间/镜像可见性核验
 *   node scripts/rnx11_cdp_console_kit.cjs agentarts  # AgentArts 智能体绑定与 sandbox 状态
 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);

const SHOT_DIR = "C:/Users/Liii/Desktop/seahawk/artifacts/demo-video-track3/cdp-console-kit";

async function connect() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  return { b, ctx, pages: ctx.pages() };
}

function findPage(pages, keyword) {
  if (keyword) {
    const hit = pages.find((p) => p.url().includes(keyword));
    if (hit) return hit;
  }
  return pages.find((p) => p.url().includes("console.huaweicloud.com")) || pages[0];
}

async function dump(page, name) {
  await page.waitForTimeout(2500);
  const text = await page.locator("body").innerText().catch(() => "");
  const fs = require("fs");
  fs.mkdirSync(SHOT_DIR, { recursive: true });
  const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
  await page.screenshot({ path: `${SHOT_DIR}/${name}-${stamp}.png`, fullPage: false });
  return text;
}

async function main() {
  const action = process.argv[2] || "state";
  const { b, ctx, pages } = await connect();
  try {
    if (action === "state") {
      for (const p of pages) {
        const url = p.url();
        console.log("tab:", url.slice(0, 100));
      }
      const page = findPage(pages);
      const text = await dump(page, "state");
      console.log("---body[:800]---");
      console.log(text.slice(0, 800).replace(/\n+/g, " | "));
      console.log("登录态判定:", {
        hasHid: text.includes("hid_b7bcgi"),
        hasConsoleMenu: text.includes("服务列表") || text.includes("总览"),
        isLoginPage: page.url().includes("authui/login"),
      });
      return;
    }
    console.log("action 未实现（先 state 确认页面结构后逐步扩展）:", action);
  } finally {
    await b.close();
  }
}

main().catch((e) => {
  console.error(e.message || e);
  process.exit(1);
});
