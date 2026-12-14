/* CDP:读 projects 找 cn-southwest-2 project_id。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  const page = ctx.pages().find(p => p.url().includes("agent-identity"));
  const res = await page.evaluate(async () => {
    const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
    const r = await fetch(`/agent-identity/rest/iam/v3/projects`, { credentials: "include", headers: { cftk } });
    const j = JSON.parse(await r.text());
    const sw2 = (j.projects || []).find(p => p.name === "cn-southwest-2");
    return { project_id: sw2?.id, name: sw2?.name, total: (j.projects || []).length };
  });
  console.log(JSON.stringify(res));
  await b.close();
}
main().catch(e => { console.error("ERR:", e.message.slice(0, 200)); process.exit(1); });
