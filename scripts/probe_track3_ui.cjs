/* 探针:登录+三页面截屏,验证 UI 状态(不录像)。 */
const path = require("path");
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
const ROOT = "C:/Users/Liii/Desktop/seahawk";
const OUT = path.join(ROOT, "artifacts/demo-video-track3/probe");
const CHROME = "C:/Program Files/Google/Chrome/Application/chrome.exe";
const BASE = "http://127.0.0.1:5174";

async function main() {
  require("fs").mkdirSync(OUT, { recursive: true });
  const b = await chromium.launch({ headless: true, executablePath: CHROME, args: ["--no-sandbox"] });
  const ctx = await b.newContext({ viewport: { width: 1920, height: 1080 }, locale: "zh-CN" });
  const pg = await ctx.newPage();
  await pg.goto(BASE + "/login", { waitUntil: "domcontentloaded" });
  await pg.waitForTimeout(1500);
  await pg.screenshot({ path: path.join(OUT, "0_login.png") });
  // 登录表单:探测输入框
  const inputs = await pg.locator("input").count();
  console.log("login inputs:", inputs);
  await pg.locator("input").nth(0).fill("admin");
  await pg.locator("input").nth(1).fill("admin123456", { timeout: 5000 }).catch(async () => {
    // 可能只有单个 input(验证码等),打印页面文本辅助排错
    console.log("page text:", (await pg.locator("body").innerText()).slice(0, 300));
  });
  await pg.screenshot({ path: path.join(OUT, "1_filled.png") });
  await pg.getByRole("button", { name: "登 录" }).click().catch(async () => { await pg.getByRole("button", { name: "登录" }).click(); });
  await pg.waitForTimeout(4000);
  console.log("url after login:", pg.url());
  await pg.screenshot({ path: path.join(OUT, "2_after_login.png") });
  await pg.goto(BASE + "/dashboard", { waitUntil: "domcontentloaded" });
  await pg.waitForTimeout(9000);
  await pg.screenshot({ path: path.join(OUT, "3_dashboard.png") });
  await pg.goto(BASE + "/knowledge", { waitUntil: "domcontentloaded" });
  await pg.waitForTimeout(4000);
  await pg.screenshot({ path: path.join(OUT, "4_knowledge.png") });
  console.log("knowledge text:", (await pg.locator("body").innerText()).slice(0, 400).replace(/\n/g, " | "));
  await pg.goto(BASE + "/assistant", { waitUntil: "domcontentloaded" });
  await pg.waitForTimeout(3000);
  await pg.screenshot({ path: path.join(OUT, "5_assistant.png") });
  console.log("assistant text:", (await pg.locator("body").innerText()).slice(0, 300).replace(/\n/g, " | "));

  // 本体 tab + 问答 tab 探针
  await pg.goto(BASE + "/knowledge", { waitUntil: "domcontentloaded" });
  await pg.waitForTimeout(3000);
  await pg.getByText("本体", { exact: true }).first().click().catch(e => console.log("本体 click fail:", e.message));
  await pg.waitForTimeout(8000);
  await pg.screenshot({ path: path.join(OUT, "6_ontology.png") });
  await pg.getByText("问答", { exact: true }).first().click().catch(e => console.log("问答 click fail:", e.message));
  await pg.waitForTimeout(3000);
  await pg.screenshot({ path: path.join(OUT, "7_qa_tab.png") });
  const taCount = await pg.locator("textarea").count();
  const inpCount = await pg.locator("input").count();
  const placeholders = await pg.locator("textarea, input[type=text]").evaluateAll(els => els.map(e => e.placeholder || e.getAttribute("placeholder") || "").filter(Boolean));
  console.log("qa tab: textarea=", taCount, "input=", inpCount, "placeholders=", JSON.stringify(placeholders));
  console.log("qa text:", (await pg.locator("body").innerText()).slice(0, 500).split('\n').join(" | "));
  await b.close();
}
main().catch((e) => { console.error(e); process.exit(1); });

