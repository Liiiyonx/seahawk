/* 截屏 4 个实测数据页(精确 1920×1080)+ 托管平台存档图合成输入检查。
 * 用法: node scripts/capture_track3_stills.cjs
 */
const path = require("path");
const fs = require("fs");
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);

const ROOT = "C:/Users/Liii/Desktop/seahawk";
const SRC = path.join(ROOT, "artifacts/demo-video-track3/stills_src");
const OUT = path.join(ROOT, "artifacts/demo-video-track3/stills");
const CHROME = "C:/Program Files/Google/Chrome/Application/chrome.exe";

async function main() {
  fs.mkdirSync(OUT, { recursive: true });
  const b = await chromium.launch({ headless: true, executablePath: CHROME, args: ["--no-sandbox", "--force-color-profile=srgb"] });
  const ctx = await b.newContext({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1, locale: "zh-CN" });
  const pg = await ctx.newPage();
  for (const name of ["s5_audit", "s6_standards", "s7_multimodal", "s9_route", "s10_timetravel", "s11_runtrace", "s12_drift"]) {
    await pg.goto("file:///" + path.join(SRC, name + ".html").replace(/\\/g, "/"));
    await pg.waitForTimeout(600);
    await pg.screenshot({ path: path.join(OUT, name + ".png") });
    console.log("shot:", name);
  }
  await b.close();
}
main().catch((e) => { console.error(e); process.exit(1); });
