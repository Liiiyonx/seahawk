/* 实拍三场景:Playwright recordVideo 1920×1080(webm,实时),逐场景独立上下文。
 * 用法: node scripts/record_track3_live.cjs
 * 产出: artifacts/demo-video-track3/scenes/live_s{2,3,4}_*.webm
 */
const path = require("path");
const fs = require("fs");
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);

const ROOT = "C:/Users/Liii/Desktop/seahawk";
const OUT = path.join(ROOT, "artifacts/demo-video-track3/scenes");
const CHROME = "C:/Program Files/Google/Chrome/Application/chrome.exe";
const BASE = "http://127.0.0.1:5174";

const sleep = (ms) => pg_wait(ms);
const pg_wait = null; // 占位,实际用 page.waitForTimeout

async function login(page, { slow = false } = {}) {
  await page.goto(BASE + "/login", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(1800);
  const user = page.locator("input").nth(0);
  const pass = page.locator("input").nth(1);
  if (slow) {
    await user.click();
    await user.type("admin", { delay: 110 });
    await page.waitForTimeout(400);
    await pass.click();
    await pass.type("admin123456", { delay: 90 });
  } else {
    await user.fill("admin");
    await pass.fill("admin123456");
  }
  await page.waitForTimeout(500);
  await page
    .getByRole("button", { name: "登 录" })
    .click()
    .catch(() => page.getByRole("button", { name: "登录" }).click());
  await page.waitForURL("**/dashboard", { timeout: 20000 });
  await page.waitForTimeout(1200);
}

async function scene2(b) {
  const ctx = await b.newContext({
    viewport: { width: 1920, height: 1080 },
    locale: "zh-CN",
    recordVideo: { dir: OUT, size: { width: 1920, height: 1080 } },
  });
  const page = await ctx.newPage();
  await login(page, { slow: true });
  // 大屏:等待四路流 + 3D 态势,轻移鼠标制造自然感
  await page.waitForTimeout(9000);
  const reconnect = page.getByRole("button", { name: "重新连接" });
  if ((await reconnect.count()) > 0) {
    await reconnect.first().click().catch(() => {});
  }
  await page.waitForTimeout(6000);
  await page.mouse.move(660, 540);
  await page.waitForTimeout(2500);
  await page.mouse.move(1100, 500, { steps: 25 });
  await page.waitForTimeout(6000);
  await page.screenshot({ path: path.join(OUT, "s2_final_check.png") });
  await ctx.close();
}

async function scene3(b) {
  const ctx = await b.newContext({
    viewport: { width: 1920, height: 1080 },
    locale: "zh-CN",
    recordVideo: { dir: OUT, size: { width: 1920, height: 1080 } },
  });
  const page = await ctx.newPage();
  await login(page);
  await page.goto(BASE + "/knowledge", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(4500);
  // 资产列表缓慢滚动(能看到法典/公报资产)
  await page.mouse.wheel(0, 500);
  await page.waitForTimeout(3500);
  await page.mouse.wheel(0, 400);
  await page.waitForTimeout(3500);
  await page.mouse.wheel(0, -900);
  await page.waitForTimeout(3000);
  // 本体 tab:版本列表(v6 已发布) + 节点表
  await page.getByText("本体", { exact: true }).first().click();
  await page.waitForTimeout(7000);
  await page.mouse.wheel(0, 420);
  await page.waitForTimeout(4000);
  await page.mouse.wheel(0, 420);
  await page.waitForTimeout(5000);
  await page.mouse.wheel(0, -840);
  await page.waitForTimeout(6000);
  await ctx.close();
}

async function scene4(b) {
  const ctx = await b.newContext({
    viewport: { width: 1920, height: 1080 },
    locale: "zh-CN",
    recordVideo: { dir: OUT, size: { width: 1920, height: 1080 } },
  });
  const page = await ctx.newPage();
  await login(page);
  await page.goto(BASE + "/knowledge", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(3500);
  await page.getByText("问答", { exact: true }).first().click();
  await page.waitForTimeout(2500);
  const qInput = page.locator("input").nth(0);
  await qInput.click();
  await qInput.type("近岸海域水质类别比例是多少?优良点位比例如何?", { delay: 85 });
  await page.waitForTimeout(600);
  await page.getByRole("button", { name: "提问" }).click();
  // 等待回答出现(结果区离开"尚未提问"),上限 60s
  await page.getByText("尚未提问").waitFor({ state: "hidden", timeout: 60000 }).catch(() => {});
  await page.waitForTimeout(6000);
  // 第二问:漏油(诚实拒答)
  const oil = page.getByText("辖区内发现疑似漏油事件", { exact: false }).first();
  await oil.click().catch(() => {});
  await page.waitForTimeout(800);
  await page.getByRole("button", { name: "提问" }).click();
  await page.waitForTimeout(20000);
  await page.screenshot({ path: path.join(OUT, "s4_final_check.png") });
  await ctx.close();
}

async function main() {
  fs.mkdirSync(OUT, { recursive: true });
  const b = await chromium.launch({ headless: true, executablePath: CHROME, args: ["--no-sandbox"] });
  console.log("scene2 ...");
  await scene2(b);
  console.log("scene3 ...");
  await scene3(b);
  console.log("scene4 ...");
  await scene4(b);
  await b.close();
  const files = fs.readdirSync(OUT).filter((f) => f.endsWith(".webm"));
  console.log("videos:", files);
}
main().catch((e) => { console.error(e); process.exit(1); });
