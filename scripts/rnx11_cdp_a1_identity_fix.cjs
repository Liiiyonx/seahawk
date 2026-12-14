/* CDP:a1 身份 secret 重建 + PUT key(复用已验证配方)。 */
const { chromium } = require(
  "C:/Users/Liii/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright-core"
);
const fs = require("fs");
const ID_NAME = "agent-agent-arts-rnx10-seasight-a1";
const NEW_KEY = "sk-seasight-a1-rnx11-" + Math.random().toString(36).slice(2, 12) + Math.random().toString(36).slice(2, 14);
const PROJECT = "01a0eaa0d6d473d6bb18f46bdd9eaef7";
async function main() {
  const b = await chromium.connectOverCDP("http://127.0.0.1:9222");
  const ctx = b.contexts()[0];
  let page = ctx.pages().find(p => p.url().includes("agent-identity"));
  if (!page) page = await ctx.newPage();
  await page.goto("https://console.huaweicloud.com/agent-identity/?region=cn-southwest-2#/workloadIdentity/list", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(10000);
  const res = await page.evaluate(async ({ ID_NAME, NEW_KEY, PROJECT }) => {
    const cftk = (document.cookie.match(/(?:^|;\s*)cftk=([^;]+)/) || [])[1] || "";
    async function req(u, method = "GET", body = null) {
      const r = await fetch(u, { method, credentials: "include", headers: { "Content-Type": "application/json", "cftk": cftk }, body: body ? JSON.stringify(body) : undefined });
      const t = await r.text().catch(() => "");
      return { status: r.status, body: t.slice(0, 800) };
    }
    const base = `/agent-identity/rest/v1/workload-identities/${ID_NAME}`;
    const out = {}
    // 1) 身份详情(拿 secret 名)
    const det = await req(base);
    out.detail_status = det.status;
    let secretName = null;
    try {
      const j = JSON.parse(det.body);
      secretName = j.workload_identity?.api_key_secret?.secret_name || null;
      out.secret_name = secretName;
    } catch (e) { out.detail = "detail response was not JSON"; }
    if (!secretName) return out;
    // 2) CSMS 重建 secret(先查在不在)
    const chk = await req(`/dew/v1/${PROJECT}/secrets/${secretName}`);
    out.secret_exists = chk.status === 200;
    if (!out.secret_exists) {
      out.create = await req(`/dew/v1/${PROJECT}/secrets`, "POST", {
        name: secretName,
        secret_string: NEW_KEY,
        secret_type: "COMMON",
        description: "SeaSight a1 inbound API key (R-NX-11 rebuild 2026-11-15)",
      });
    }
    // 3) PUT identity(key 名沿用原记录,值=新 key;先读原配置拿 key 名)
    const cfg = await req(`${base}/authorizer-configuration`);
    let keyName = "APIKey-seasight-rnx10";
    try {
      const cj = JSON.parse(cfg.body);
      const keys = cj.workload_identity_authorizer_configuration?.authorizer_configuration?.key_auth?.api_keys || [];
      if (keys.length) keyName = keys[0].api_key_name;
      out.existing_key_name = keyName;
      out.cfg_status_before = cfg.status;
    } catch (e) { out.cfg_before = "configuration response was not JSON"; }
    out.put = await req(base, "PUT", {
      name: ID_NAME,
      authorizer_type: "API_KEY",
      authorizer_configuration: { key_auth: { api_keys: [{ api_key_name: keyName, api_key: NEW_KEY }] } },
    });
    // 4) 验证
    const cfg2 = await req(`${base}/authorizer-configuration`);
    out.cfg_after_status = cfg2.status;
    try {
      const cj2 = JSON.parse(cfg2.body);
      const k = cj2.workload_identity_authorizer_configuration?.authorizer_configuration?.key_auth?.api_keys?.[0];
      out.after = { configured: Boolean(k?.api_key), matches: k?.api_key === NEW_KEY };
    } catch (e) {}
    for (const name of Object.keys(out)) {
      if (out[name] && typeof out[name] === "object" && "status" in out[name]) {
        out[name] = { status: out[name].status };
      }
    }
    return out;
  }, { ID_NAME, NEW_KEY, PROJECT });
  console.log(JSON.stringify(res, null, 1));
  await b.close();
}
main().catch(e => { console.error("ERR:", String(e.message).replaceAll(NEW_KEY, "<redacted>").slice(0, 300)); process.exit(1); });
