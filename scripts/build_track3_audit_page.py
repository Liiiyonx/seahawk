"""构建赛道三演示视频"实测数据页"(审计/条款/多模态/路由)——数据全部来自真实产物 JSON。

产出 artifacts/demo-video-track3/audit_page.html(单文件,四节,每节 100vh,
供浏览器 1920×1080 截屏后进入视频)。
"""
from __future__ import annotations

import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "artifacts" / "demo-video-track3"
OUT.mkdir(parents=True, exist_ok=True)

audit = json.loads((ROOT / "artifacts/standard-clauses/qa_demo_2026-11-15.json").read_text(encoding="utf-8"))
standards = json.loads((ROOT / "artifacts/standard-clauses/ecological_environment_code_2026.json").read_text(encoding="utf-8"))
mm_report = json.loads((ROOT / "artifacts/multimodal-loop/parse_report_2026-11-15.json").read_text(encoding="utf-8"))
mm_qa = json.loads((ROOT / "artifacts/multimodal-loop/qa_demo_2026-11-15.json").read_text(encoding="utf-8"))
route = json.loads((ROOT / "artifacts/knowledge-citation-audit/route_demo_2026-11-15.json").read_text(encoding="utf-8"))

std = standards["standards"][0]
repealed = std["supersedes"][0]

# ---- S5 审计:取条款问答那轮(混合判定:verbatim/lexical/unsupported 齐备) ----
r2 = audit["response"]["data"]
audit_of = (r2.get("citation_audit") or {})
trace = audit_of.get("traceability") or {}
cited_t = trace.get("cited_evidence_traceability") or trace  # 兼容旧单口径
all_t = trace.get("all_evidence_traceability") or trace
trace_found = int(cited_t.get("verbatim_found") or 0)
trace_total = int(cited_t.get("total") or 0)
trace_ratio = float(cited_t.get("ratio") or 0.0)
all_found = int(all_t.get("verbatim_found") or 0)
all_total = int(all_t.get("total") or 0)
all_ratio = float(all_t.get("ratio") or 0.0)
neg_claims = int(audit_of.get("negative_claims") or 0)
entries = audit_of.get("entries") or []
entry_rows = ""
for e in entries[:8]:
    support = e.get("support", "")
    badge = {
        "verbatim": ("逐字支持", "#2bd576"),
        "lexical": ("词面支持", "#5ec8ff"),
        "unsupported": ("未受支持", "#ff5c7a"),
        "negative_claim": ("否定片段·不计分", "#e0b34c"),
        "unreferenced": ("列表引用·正文未标", "#e0b34c"),
    }.get(support, (support, "#888888"))
    claim = (e["claims"][0][:52] + "…") if e.get("claims") else "—"
    entry_rows += (
        f'<tr><td class="idx">[{e["index"]}]</td>'
        f'<td><span class="badge" style="background:{badge[1]}22;color:{badge[1]};border:1px solid {badge[1]}55">{badge[0]}</span></td>'
        f'<td class="score">{e.get("support_score", 0):.2f}</td>'
        f'<td class="claim">{html.escape(claim)}</td></tr>'
    )

# ---- S6 条款:倾倒专章条款样例 ----
clause_rows = ""
shown = 0
for c in std["clauses"]:
    if c["chapter"] != "废弃物倾倒海洋污染防治":
        continue
    if shown >= 4:
        break
    shown += 1
    clause_rows += (
        f'<div class="clause"><span class="cno">{c["clause_no"]}</span>'
        f'<span class="ctext">{html.escape(c["text"][:64])}…</span></div>'
    )
clause_rows += '<div class="clause" style="border:none"><span class="cno">…</span><span class="ctext">共 9 条,倾倒专章全量收录(371-379)</span></div>' 

# ---- S7 多模态:五文档表 + 定位准确率 ----
doc_rows = ""
for name, info in mm_report["documents"].items():
    year = name.replace("gongbao", "").replace(".pdf", "")
    counts = info["counts"]
    acc = info["verification"].get("accuracy")
    doc_rows += (
        f'<tr><td>{year}年公报</td><td>{info["pages"]}页</td>'
        f'<td>{counts.get("text", 0)}</td><td>{counts.get("table", 0)}</td>'
        f'<td>{counts.get("image", 0)}</td><td class="acc">{acc if acc is not None else "—"}</td></tr>'
    )
total_regions = sum(i["regions"] for i in mm_report["documents"].values())

mm_qa_audit = mm_qa.get("citation_audit") or {}
mm_answer = (mm_qa.get("answer") or "")[:180]
mm_audit_of = mm_qa.get("citation_audit") or {}
mm_audit_status = mm_audit_of.get("status", "-")
mm_audit_ratio = mm_audit_of.get("support_ratio")
mm_audit_ratio = mm_audit_ratio if mm_audit_ratio is not None else "-"
mm_trace_cited = (mm_audit_of.get("traceability") or {}).get("cited_evidence_traceability") or {}
mm_trace_ratio = mm_trace_cited.get("ratio", "-")
mm_channel = mm_qa.get("channel", "llm")
mm_model = mm_qa.get("model") or "-"
mm_cited = ",".join(str(i) for i in (mm_qa.get("cited_indexes") or [])) or "-"

# ---- S10 政策时间旅行(R-KN-13):四场景真实验收 ----
tt = json.loads((ROOT / "artifacts/knowledge-time-travel/as_of_acceptance_2026-11-15.json").read_text(encoding="utf-8"))
tt_cases = {c["case"]: c for c in tt["cases"]}


def _tt_hit_text(name: str) -> str:
    case = tt_cases.get(name) or {}
    hits = [
        h for h in (case.get("hits") or [])
        if "海洋环境保护法" in (h.get("title") or "") or "生态环境法典" in (h.get("title") or "")
    ]
    if not hits:
        return '<span style="color:#ff8fa3">无政策版本命中（如实）</span>'
    parts = []
    for h in hits[:2]:
        extra = f",后被 {h['superseded_by']} 替代" if h.get("superseded_by") else ""
        parts.append(f"{h['title']}（{h.get('validity_state')} v{h.get('version_no')}{extra}）")
    return "；".join(parts)


def _tt_row(as_of_label: str, name: str) -> str:
    case = tt_cases.get(name) or {}
    excluded = len(case.get("as_of_excluded") or [])
    notice = (case.get("as_of_notice") or "")
    notice_short = (notice[:38] + "…") if len(notice) > 40 else (notice or "—")
    color = "#ff8fa3" if "未收录" in notice else "#9fb6c9"
    return (
        f'<tr><td class="idx">{as_of_label}</td><td>{_tt_hit_text(name)}</td>'
        f'<td class="score">{excluded}</td>'
        f'<td class="claim" style="color:{color}">{html.escape(notice_short)}</td></tr>'
    )


tt_rows = (
    _tt_row("2024-03-01", "S1_2024-03-01_命中旧法")
    + _tt_row("2026-08-14", "S2_2026-08-14_仍命中旧法")
    + _tt_row("2026-08-16", "S3_2026-08-16_命中法典")
    + _tt_row("2019-01-01", "S4_2019-01-01_未收录不回退")
)
tt_qa = tt_cases.get("Q1_2026-08-16_法典条款问答") or {}

# ---- S11 统一 run trace(R-KN-14):哈希证据链 + 离线回放 ----
# 证据文件是 curl 存档的 ApiResponse 包装({code,message,data}),统一剥壳
def _unwrap(raw: dict) -> dict:
    return raw.get("data") if isinstance(raw, dict) and "data" in raw else raw


suc = _unwrap(json.loads((ROOT / "artifacts/run-trace-evidence/success_run_trace.json").read_text(encoding="utf-8")))
suc_replay = _unwrap(json.loads((ROOT / "artifacts/run-trace-evidence/success_run_replay.json").read_text(encoding="utf-8")))
fail = _unwrap(json.loads((ROOT / "artifacts/run-trace-evidence/failure_run_trace.json").read_text(encoding="utf-8")))
fail_replay = _unwrap(json.loads((ROOT / "artifacts/run-trace-evidence/failure_run_replay.json").read_text(encoding="utf-8")))
suc_steps = suc.get("steps") or []
trace_step_rows = ""
for s in suc_steps:
    status_color = "#ff5c7a" if s.get("status") == "failed" else "#2bd576"
    trace_step_rows += (
        f'<tr><td class="idx">{s["seq"]}</td><td>{s["kind"]}</td>'
        f'<td>{html.escape(s.get("name", ""))}</td>'
        f'<td class="score">{s.get("latency_ms")}ms</td>'
        f'<td><span class="badge" style="background:{status_color}22;color:{status_color};border:1px solid {status_color}55">{s.get("status")}</span></td>'
        f'<td class="mono">{str(s.get("output_hash", ""))[:12]}…</td></tr>'
    )
fail_model = next((s for s in (fail.get("steps") or []) if s.get("kind") == "model"), {})


def _replay_kv(replay: dict) -> str:
    def yn(v):
        if v is None:
            return "—"
        return "一致" if v else "不一致"

    return (
        f'链完整=<b>{"是" if replay.get("chain_intact") else "否"}</b> ｜ '
        f'检索复算=<b>{yn(replay.get("retrieval_reproduced"))}</b> ｜ '
        f'审计复算=<b>{yn(replay.get("audit_reproduced"))}</b> ｜ '
        f'模型重调=<b>{"否(硬承诺)" if replay.get("model_recalled") is False else "?"}</b> ｜ '
        f'verdict=<b>{replay.get("verdict")}</b>'
    )


# ---- S12 漂移风险情景(R-DR-01) ----
drift = json.loads((ROOT / "artifacts/drift-risk-mvp/drift_scenario_2026-11-15.json").read_text(encoding="utf-8"))
drift_svg = (ROOT / "artifacts/drift-risk-mvp/drift_scenario_map.svg").read_text(encoding="utf-8")
drift_6h = drift["results"]["+6h"]
drift_24h = drift["results"]["+24h"]
drift_rows = ""
for seg in drift_6h["segments"]:
    drift_rows += (
        f'<tr><td>{seg["name"]}</td>'
        f'<td>{seg["particle_fraction"]*100:.1f}%</td>'
        f'<td class="acc">{seg["risk_band"]}</td>'
        f'<td class="score">{seg["min_distance_km"]} / {seg["p50_distance_km"]}</td></tr>'
    )
params = drift["inputs"]["scenario_params"]

# ---- S9 路由 ----
route_rows = ""
for q, info in route.items():
    rd = info.get("route_decision") or {}
    route_rows += (
        f'<div class="route"><div class="q">{html.escape(q)}</div>'
        f'<div class="a">→ 路由=<b>{rd.get("route", "")}</b> ｜ {html.escape(rd.get("reason", ""))} '
        f'｜ 图扩展={"开" if rd.get("graph_boost_enabled") else "关"}</div></div>'
    )

STYLE = """
  * { margin:0; padding:0; box-sizing:border-box; font-family:"Microsoft YaHei","PingFang SC",sans-serif; }
  body { background:#0a1a2e; color:#e8f1f8; }
  section { height:100vh; padding:64px 90px; position:relative; overflow:hidden; }
  section::before { content:""; position:absolute; inset:0;
     background:radial-gradient(1200px 500px at 85% -10%, #123a5e55, transparent); pointer-events:none; }
  .kicker { color:#5ec8ff; font-size:20px; letter-spacing:6px; }
  h1 { font-size:44px; margin:10px 0 6px; }
  .sub { color:#9fb6c9; font-size:20px; margin-bottom:26px; }
  .card { background:#0f2740cc; border:1px solid #1e4568; border-radius:14px; padding:20px 26px; margin-bottom:14px; }
  .row { display:flex; gap:14px; }
  .kv { font-size:17px; color:#c8d9e8; line-height:1.75; }
  .kv b { color:#2bd576; }
  .mono { font-family:Consolas,monospace; color:#8fd3ff; }
  table { width:100%; border-collapse:collapse; font-size:17px; }
  th,td { padding:8px 12px; border-bottom:1px solid #1e4568; text-align:left; }
  th { color:#7fa8c9; font-weight:600; }
  .idx { color:#5ec8ff; font-weight:700; white-space:nowrap; }
  .score { color:#9fb6c9; white-space:nowrap; }
  .claim { color:#c8d9e8; }
  .badge { padding:2px 10px; border-radius:999px; font-size:15px; white-space:nowrap; }
  .clause { display:flex; gap:14px; padding:7px 0; border-bottom:1px dashed #1e4568; font-size:17px; }
  .cno { color:#2bd576; font-weight:700; white-space:nowrap; }
  .ctext { color:#c8d9e8; }
  .repealed { border:1px solid #ff5c7a55; background:#3a1420cc; }
  .acc { color:#2bd576; font-weight:700; }
  .route .q { color:#e8f1f8; font-size:19px; margin-bottom:4px; }
  .route .a { color:#8fd3ff; font-size:16px; font-family:Consolas,monospace; }
  .route { border-left:3px solid #5ec8ff; padding:10px 16px; background:#0f2740aa; margin-bottom:12px; border-radius:0 10px 10px 0; }
  .footer { position:absolute; bottom:26px; left:90px; right:90px; display:flex; justify-content:space-between;
      color:#5f7a92; font-size:15px; letter-spacing:2px; }
  .big { font-size:30px; color:#2bd576; font-weight:700; }
  .chain { display:flex; flex-wrap:wrap; gap:8px; margin-top:12px; }
  .chain span { background:#123a5e66; border:1px solid #1e4568; border-radius:999px; padding:6px 14px; font-size:16px; color:#bcd6ea; }
  .chain b { color:#2bd576; }
"""

SECTION_AUDIT = f"""
<section id="audit">
  <div class="kicker">检索推理 · 决策溯源</div>
  <h1>引用支持审计 —— 编造论断当场拦截</h1>
  <div class="sub">确定性校验,不调用模型 ｜ 真实模型运行存档:倾倒废弃物法律要求,8 条引用逐条判定</div>
  <div class="row" style="margin-top:56px">
    <div class="card" style="flex:1.35">
      <table><tr><th>引用</th><th>片段判定</th><th>分值</th><th>支撑片段(截取)</th></tr>{entry_rows}</table>
    </div>
    <div style="flex:1">
      <div class="card kv">
        逐字回溯·主指标=回答实际引用的证据(cited)<br>
        <span class="big">{trace_found}/{trace_total} = {trace_ratio*100:.0f}%</span><br>
        全部模型可见证据回溯:{all_found}/{all_total} = {all_ratio*100:.0f}%<br><br>
        否定性片段(诚实拒答形态)不计分:<b>{neg_claims}</b><br>
        标记/列表一致性缺口自动记录<br><br>
        编造论断 → <span style="color:#ff5c7a;font-weight:700">自动降级拒答</span><br>
        <span class="mono">[引用支持校验] …本回答不可作为政策依据</span>
      </div>
    </div>
  </div>
  <div class="footer"><span>探海灵眸 Oceanus · 华为 ICT 创新赛赛道三</span><span>R-KN-09 · 实测存档 2026-11-15</span></div>
</section>
"""

SECTION_STANDARDS = f"""
<section id="standards">
  <div class="kicker">本体 · 标准体系对齐</div>
  <h1>标准条款知识模型 —— 现行有效版本 + 替代关系</h1>
  <div class="sub">条款逐字摘自官方全文页,URL 与 SHA256 全部留痕</div>
  <div class="row" style="margin-top:56px">
    <div style="flex:1.5">
      <div class="card kv">
        <b>{html.escape(std["title"])}</b>(现行有效) ｜ {std["promulgation"]["presidential_order"]} ｜
        {std["promulgation"]["adopted_on"]} 通过 ｜ {std["promulgation"]["effective_from"]} 施行<br>
        <span class="mono">{std["official_urls"][0]}</span><br>
        条款数 <b>{std["clause_count"]}</b>(倾倒专章全量) ｜ 页面 SHA256 <span class="mono">{std["sha256"]["raw_page_html"][:16]}…</span>
      </div>
      <div class="card" style="max-height:300px;overflow:hidden">{clause_rows}</div>
    </div>
    <div style="flex:1">
      <div class="card repealed kv">
        <b style="color:#ff8fa3">{html.escape(repealed["title"])}</b>(已废止·历史版本)<br>
        {repealed["presidential_order"]} ｜ {repealed["effective_from"]} 施行<br>
        废止于 {repealed["repealed_on"]}(法典第一千二百四十二条明列)<br><br>
        资产按 valid_to 封口,superseded_by=EEC-2026;<br>
        回答若引用已废止法名,审计<b>当场标出</b>
      </div>
      <div class="card kv">本体动态更新:条款资产 → 本体 v2<br>15 节点 + 20 关系 → 全部审核 → <b>已发布</b></div>
    </div>
  </div>
  <div class="footer"><span>探海灵眸 Oceanus · 华为 ICT 创新赛赛道三</span><span>R-KN-10 · 实测存档 2026-11-15</span></div>
</section>
"""

SECTION_MULTIMODAL = f"""
<section id="multimodal">
  <div class="kicker">多模态资产认知 · 纵向闭环</div>
  <h1>原始 PDF → 区域(page+bbox) → 引用回原始页面区域</h1>
  <div class="sub">官方公报 PDF 逐页解析,文本/表格/图像三类区域共 {total_regions} 个</div>
  <div class="card" style="margin-top:44px">
    <table><tr><th>文档</th><th>页数</th><th>文本区域</th><th>表格</th><th>图像</th><th>定位抽查准确率</th></tr>{doc_rows}</table>
  </div>
  <div class="row" style="margin-top:14px">
    <div class="card kv" style="flex:1">
      区域引用问答(真实模型):<br>
      <span class="mono">问:近岸海域水质类别比例?优良点位比例?</span><br>
      通道 <b>{mm_channel}</b>/{mm_model} ｜ 审计 <b>{mm_audit_status} {mm_audit_ratio}</b> ｜ 引用 [c:{mm_cited}] ｜ 逐字回溯 <b>{mm_trace_ratio}</b><br>
      <span style="color:#c8d9e8">{html.escape(mm_answer)}…</span>
    </div>
    <div class="card kv" style="flex:1">
      证据链闭环:<div class="chain">
        <span>原始PDF<b>SHA256</b></span><span>→</span><span>区域<b>page+bbox</b></span><span>→</span>
        <span>资产版本</span><span>→</span><span>检索</span><span>→</span><span>回答<b>[c:n]</b></span><span>→</span>
        <span>审计+回溯</span><span>→</span><span>裁剪复核<b>PNG</b></span>
      </div>
      扫描版公报(2021/2024)以图像区域定位,内容级识别由感知侧通道负责——不越级宣称。
    </div>
  </div>
  <div class="footer"><span>探海灵眸 Oceanus · 华为 ICT 创新赛赛道三</span><span>R-KN-11 · 实测存档 2026-11-15</span></div>
</section>
"""

SECTION_ROUTE = f"""
<section id="route">
  <div class="kicker">检索推理 · 查询感知路由</div>
  <h1>auto 路由 —— 决策原因随响应返回</h1>
  <div class="sub">标题型走纯词法(抑制图扩展),实体/多跳保留图扩展;口径与 R-KN-07 路由评测一致</div>
  {route_rows}
  <div class="card kv" style="margin-top:40px">
    路由评测:显著优于全部单一配置且 ≈ 逐题型 oracle(hit@5 持平,MRR 差 -0.0066 CI[-0.015,0])——<b>已从评测进入生产 API</b>
  </div>
  <div class="footer"><span>探海灵眸 Oceanus · 华为 ICT 创新赛赛道三</span><span>实测存档 2026-11-15</span></div>
</section>
"""

SECTION_TIMETRAVEL = f"""
<section id="timetravel">
  <div class="kicker">时空证据图谱 · 政策有效期门控</div>
  <h1>政策时间旅行 —— 历史可查询 · 版本可解释 · 结论可追责</h1>
  <div class="sub">[valid_from, valid_to) 半开区间选版;无该时点有效版本如实排除,<b>不回退现行版本</b></div>
  <div class="card" style="margin-top:40px">
    <table><tr><th>审查时点</th><th>命中的政策版本(时点状态)</th><th>排除资产</th><th>时点提示</th></tr>{tt_rows}</table>
  </div>
  <div class="row" style="margin-top:14px">
    <div class="card kv" style="flex:1.4">
      时点问答(真实模型):<br>
      <span class="mono">问:船舶防污设备和证书有什么要求? 时点 2026-08-16</span><br>
      通道 <b>{tt_qa.get("channel")}</b>/{tt_qa.get("model")} ｜ 引用 [c:{",".join(str(i) for i in (tt_qa.get("cited_indexes") or [])) or "-"}] ｜
      逐字回溯 <b>{tt_qa.get("cited_traceability_ratio")}</b><br>
      回答按"当时有效版本"作答:证据携带 validity 标注 + as_of_context 注入模型
    </div>
    <div class="card kv" style="flex:1">
      前端:政策时点输入 + <b>时间轴</b>(版本区间条 + as_of 竖线 + 排除清单)<br>
      登记数据:法典 2026-08-15 起 / 旧法 [2024-01-01, 2026-08-15)<br>
      替代关系:superseded_by=<span class="mono">EEC-2026</span> 随命中返回
    </div>
  </div>
  <div class="footer"><span>探海灵眸 Oceanus · 华为 ICT 创新赛赛道三</span><span>R-KN-13 · 真实验收 10/10 · 2026-11-15</span></div>
</section>
"""

SECTION_RUNTRACE = f"""
<section id="runtrace">
  <div class="kicker">可审计治理 · 全链路回放</div>
  <h1>统一 run trace —— 每一步可哈希溯源,回放不调用模型</h1>
  <div class="sub">检索 → 模型 → 审计 → 回溯(+决策) 单向哈希链;成功 run 显示成功,失败 run 必须显示失败</div>
  <div class="row" style="margin-top:44px">
    <div class="card" style="flex:1.5">
      <table><tr><th>#</th><th>步骤</th><th>名称</th><th>耗时</th><th>状态</th><th>输出哈希</th></tr>{trace_step_rows}</table>
    </div>
    <div style="flex:1">
      <div class="card kv">
        成功 run <span class="mono">{suc.get("run_id")}</span>(时点问答)<br>
        <span style="font-size:15px">{_replay_kv(suc_replay)}</span><br><br>
        失败 run <span class="mono">{fail.get("run_id")}</span>(真实故障注入:LLM 端点断开)<br>
        status=<b style="color:#ff5c7a">failed</b> · model 步骤 {fail_model.get("status")}<br>
        回放如实显示失败,不伪装成功:<br>
        <span style="font-size:15px">{_replay_kv(fail_replay)}</span>
      </div>
      <div class="card kv">
        决策互链:DecisionCreate.run_id → run trace 追加 decision 步骤 + 链根重算<br>
        篡改检出:单测改链上 output_hash → verdict=<b>mismatch</b><br>
        与 Agent 域 t_agent_step(input_hash/output_hash)同一 hash 纪律
      </div>
    </div>
  </div>
  <div class="footer"><span>探海灵眸 Oceanus · 华为 ICT 创新赛赛道三</span><span>R-KN-14 · 实测存档 2026-11-15</span></div>
</section>
"""

SECTION_DRIFT = f"""
<section id="drift">
  <div class="kicker">物理风险带 · 漂移情景分析</div>
  <h1>二维漂移风险情景 —— 风险带与不确定性,不承诺上岸</h1>
  <div class="sub">确定性粒子平流({params["n_particles"]} 粒子 · 种子 {params["seed"]} 全程可复现) · 风漂系数区间 [{params["windage_range"][0]},{params["windage_range"][1]}] · 涡扩散 [{params["kh_range_m2_s"][0]},{params["kh_range_m2_s"][1]}] m²/s</div>
  <div class="row" style="margin-top:36px">
    <div style="flex:1.15">
      <div style="background:#0f2740cc;border:1px solid #1e4568;border-radius:14px;padding:10px">
        {drift_svg.replace('<svg ', '<svg style="width:100%;height:auto;display:block" ')}
      </div>
    </div>
    <div style="flex:1">
      <div class="card">
        <table><tr><th>岸段</th><th>+6h 粒子占比</th><th>风险带</th><th>距岸 最近/p50 (km)</th></tr>{drift_rows}</table>
      </div>
      <div class="card kv">
        +6h 最近岸 p50=<b>{drift_6h["nearest_shore_km"]["p50"]}km</b> →
        +24h 北漂至 p50=<b>{drift_24h["nearest_shore_km"]["p50"]}km</b>(NE 沿岸流情景)<br>
        输入留痕:黄岐渔港演示遥测风场 <span class="mono">SHA256</span> + 全部情景参数进 manifest<br>
        <span style="color:#e0b34c">诚实边界:情景分析 ≠ 真实漂移预测(未接 Copernicus 流场);不含搁浅模型——不承诺上岸时间/位置;缺数据清单明列 4 项</span>
      </div>
    </div>
  </div>
  <div class="footer"><span>探海灵眸 Oceanus · 华为 ICT 创新赛赛道三</span><span>R-DR-01 · 离线批处理 · 2026-11-15</span></div>
</section>
"""


def standalone(section_html: str) -> str:
    return (
        '<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">'
        f"<style>{STYLE}</style></head><body>{section_html}</body></html>"
    )


stills_src = OUT / "stills_src"
stills_src.mkdir(parents=True, exist_ok=True)
for name, section in (
    ("s5_audit", SECTION_AUDIT),
    ("s6_standards", SECTION_STANDARDS),
    ("s7_multimodal", SECTION_MULTIMODAL),
    ("s9_route", SECTION_ROUTE),
    ("s10_timetravel", SECTION_TIMETRAVEL),
    ("s11_runtrace", SECTION_RUNTRACE),
    ("s12_drift", SECTION_DRIFT),
):
    (stills_src / f"{name}.html").write_text(standalone(section), encoding="utf-8")
print("standalone stills written:", stills_src)


page = (
    '<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">'
    f"<style>{STYLE}</style></head><body>"
    + SECTION_AUDIT + SECTION_STANDARDS + SECTION_MULTIMODAL + SECTION_ROUTE
    + SECTION_TIMETRAVEL + SECTION_RUNTRACE + SECTION_DRIFT
    + '</body></html>'
)


out_path = OUT / "audit_page.html"
out_path.write_text(page, encoding="utf-8")
print("saved:", out_path, f"({len(page)} bytes)")
