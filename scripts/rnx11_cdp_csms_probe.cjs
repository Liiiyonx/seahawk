/* CDP:CSMS 创建参数最小实验(判定 name 校验 vs body 结构)。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
const PROJECT = "01a0eaa0d6d473d6bb18f46bdd9eaef7";
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agent-identity"));
  const res = await page.evaluate(async (PROJECT) => {
    const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
    async function req(u, method, body) {
      const r = await fetch(u, { method, credentials: "include", headers: { "Content-Type": "application/json", "cftk": cftk }, body: body ? JSON.stringify(body) : undefined });
      const t = await r.text().catch(() => "");
      return { status: r.status, body: t.slice(0, 300) };
    }
    const base = `/dew/v1/${PROJECT}/secrets`;
    const out = {};
    // A: 标准包装,简单名
    out.a_wrapped_simple = await req(base, "POST", { secret: { name: "test-seasight-a", payload: "x", secret_type: "COMMON" } });
    // B: 无包装
    out.b_unwrapped = await req(base, "POST", { name: "test-seasight-b", payload: "x", secret_type: "COMMON" });
    // C: 标准包装 + 真实名
    out.c_wrapped_real = await req(base, "POST", { secret: { name: "workloadidentity-a890309b", payload: "x", secret_type: "COMMON" } });
    return out;
  }, PROJECT);
  console.log(JSON.stringify(res, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 300)); process.exit(1); });
