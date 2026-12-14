# 华为 ICT 大赛 创新赛道三 · 提交材料打包清单

> 版本：2.0 ｜ 日期：2026-10-24
> 依据：赛道三初赛/决赛需提交材料清单
> 上位口径：《docs/competitions/huawei-ict-track3-scoring-review.md》（评委自评）、
> 《docs/competitions/huawei-ict-track3-design-doc.md》（开发设计文档底稿）、
> 《docs/competitions/huawei-ict-track3-compliance.md》（官方赛题对照）
> 恢复执行手册：《docs/competitions/huawei-agentarts-vpc-target-runbook.md》

## 一、材料总览

| # | 材料 | 要求 | 当前状态 | 下一步 |
| --- | --- | --- | --- | --- |
| 1 | 开发设计文档 Word | 项目概述、整体方案设计、知识图谱构建方案、智能体构建方案、原始数据说明、数据处理说明 | Word 已生成：`项目文档/华为ICT赛道三_开发设计文档.docx` | 排版复核 |
| 2 | Nexent 平台智能体整体设计思路与详细说明 | 模型、工具、知识库、调用关系图、调试迭代经验、示例问答截图 | **独立提交件已生成**：`项目文档/华为ICT赛道三_Nexent智能体设计说明.docx`（底稿 `docs/competitions/huawei-ict-track3-agent-design.md`，十章 / 114 blocks）。模型与示例问答为 R-NX-09（本地官方源码部署，DeepSeek `deepseek-v4-pro`、21 工具 + 5 Skill、HTTP 200、8 步、31 次调用、2,777 字回答、Nexent 控制台截图）；工具/知识库/调用关系图为 R-NX-01/R-NX-04/R-KN-01；华为托管平台 MCP 注册、21 工具、公网端点调用与 5 Skill 导入已登记（R-NX-05/R-NX-07）；托管平台 Agent 创建与模型配置已登记（R-NX-06）；另有 R-KN-04 本地知识域前端轨迹 | **R-NX-08 已完成（2026-10-24）**：托管平台内完整 Skill 问答跑通（vpc2 智能体 + VPC TLS 模型中转；真实模型、诚实拒答；登记于 `hosted-skill-qa-2026-10-24-RNX08-COMPLETED.yaml`）；材料 2 第八章已同步。另有 R-LLM-01/02 真模型评测与 R-KN-06 生成式问答（含前端工作台） |
| 3 | json / 知识库 / MCP 文件说明 | 随设计说明同步提交 | **独立提交件已生成**：`docs/competitions/huawei-ict-track3-attachment-guide.md`（打包为 `03_附送文件说明.md`），四类随附文件逐项说明 + 证据等级 + 适用边界 + 提交前自检 | §4.3 已刷新（2026-10-24） |
| 4 | 答辩 PPT（决赛） | 项目设计、关键代码、知识库扩展、自定义工具、数据处理 | 未启动 | 决赛阶段再做 |
| 5 | 附加分：多行业模板轻量化迁移适配验证 | 至少一个非海洋行业配置跑通 | 已完成 E1 演示级：`artifacts/skill-migration/`（R-MG-01，海洋/医疗/政务三领域，检索命中 3/3） | 决赛补真实行业配置 |
| 6 | 附加分：真实脱敏行业数据集效果评测 | 真实脱敏数据 + 评测结果 | 公开语料与公开行业数据两级替代评测已完成（R-OD-01/02/03，均非真实脱敏）；获取文书三件套已备（`项目文档/真实数据获取/`） | 真实脱敏数据仍待外部来源；到位后触发 R-OD-04 评测流水线 |

## 二、材料 1：开发设计文档 Word

底稿：`docs/competitions/huawei-ict-track3-design-doc.md`，已覆盖赛题要求六节：

1. 项目概述：项目名称、一句话定位、目标用户、业务痛点、赛题定位；
2. 整体方案设计：总体架构、技术栈、安全与权限边界；
3. 知识图谱构建方案：资产模型、低资源半自动本体构建、持续更新与标准对齐、算法边界；
4. 智能体构建方案：模型信息、工具信息、知识库信息、调用关系图、检索-推理双驱动、Skill 模板、调试迭代经验；
5. 原始数据说明：当前演示数据清单、真实行业数据状态；
6. 数据处理说明：登记、版本化、本体处理、检索与决策。

已转 Word：`项目文档/华为ICT赛道三_开发设计文档.docx`（由
`scripts/build_huawei_track3_docx.py` 生成）。转 Word 时保留诚实口径：
本地官方源码部署的完整 LLM Skill 问答（R-NX-09）与华为托管平台的 MCP
注册/公网端点调用分别标注，不等于托管平台完整 Skill 问答（R-NX-07
`blocked`）；演示数据不等于真实脱敏行业数据；`not_evaluated` 保持原样。

## 三、材料 3：随附文件说明

### 3.1 MCP 相关

| 文件 | 说明 |
| --- | --- |
| `integrations/nexent/mcp_server/server.py` | Oceanus Domain Cognition MCP 实现 |
| `integrations/nexent/mcp_server/requirements.txt` | MCP 运行依赖 |
| `integrations/nexent/.env.example` | 环境变量模板（不含真实密钥） |
| `integrations/nexent/README.md` | 接入说明、安全边界、工具清单 |
| `artifacts/nexent-mcp-openapi.json` | MCP 接口描述 |

### 3.2 Skills

| 文件 | 说明 |
| --- | --- |
| `integrations/nexent/skills/policy-evidence-qa/SKILL.md` | 政策证据问答 |
| `integrations/nexent/skills/marine-event-assessment/SKILL.md` | 事件研判 |
| `integrations/nexent/skills/cross-document-decision/SKILL.md` | 跨文档决策 |
| `integrations/nexent/skills/dispatch-work-order-orchestration/SKILL.md` | 工单编排 |
| `integrations/nexent/skills/decision-trace-audit/SKILL.md` | 决策轨迹审计 |

### 3.3 知识库与验收证据

| 文件 | 说明 |
| --- | --- |
| `artifacts/evolution-demo/latest.json` | R-KN-01 知识进化闭环完整请求/响应 |
| `artifacts/ontology-eval/latest.json` | R-KN-02 本体候选抽取确定性评测结果 |
| `artifacts/ontology-eval/incremental-latest.json` | R-KN-03 本体全量重抽 vs 增量追加对比（节省 63.19%，E1 相对对比） |
| `artifacts/skill-migration/evidence/latest.json` | R-MG-01 多行业模板轻量化迁移验证（三领域检索命中 3/3） |
| `artifacts/skill-migration/skill-migration-mapping.md` | R-MG-01 模板→领域角色映射与变更点说明 |
| `artifacts/knowledge-qa-trace/latest.json` | R-KN-04 示例问答轨迹 API JSON（问题→检索→决策→证据链；hop=0 直接资产引用，非多跳） |
| `artifacts/knowledge-qa-trace/01-检索结果-本体图检索与引用.png` | R-KN-04 示例问答截图：检索结果与引用 |
| `artifacts/knowledge-qa-trace/02-决策证据链-资产版本引用.png` | R-KN-04 示例问答截图：决策证据链与资产版本引用 |
| `artifacts/open-data-eval/latest.json` | R-OD-01 生态环境部公开开放通知本体抽取评测（E1，非真实脱敏） |
| `artifacts/open-data-eval/corpus/manifest.json` | R-OD-01 公开数据来源清单（来源 URL、SHA256、字数） |
| `artifacts/nexent-platform-acceptance/recheck-2026-09-29.yaml` | R-NX-03 平台侧复验记录 |
| `artifacts/nexent-platform-acceptance/agent-create-2026-09-29.yaml` | R-NX-04 Agent 配置/发布/调用关系记录 |
| `artifacts/nexent-platform-acceptance/hosted-2026-09-29.yaml` | R-NX-05 华为托管平台 MCP 注册、21 工具加载与公网端点调用记录 |
| `artifacts/nexent-platform-acceptance/hosted-agent-2026-09-29.yaml` | R-NX-06 华为托管平台 Agent 创建、DeepSeek 模型配置与公网环境 Skill 限制记录 |
| `artifacts/nexent-platform-acceptance/recheck-2026-09-30-llm-qa.yaml` | R-NX-09 本地官方源码部署完整 LLM Skill 问答登记（Agent 版本 4、DeepSeek `deepseek-v4-pro`、21 工具 / 5 Skill、HTTP 200、8 步、31 次调用、2,777 字回答） |
| `artifacts/nexent-platform-acceptance/evidence/llm-qa-2026-09-30/agent-run-sse.txt` | R-NX-09 完整 SSE 原始事件流（约 1.58 MB） |
| `artifacts/nexent-platform-acceptance/evidence/llm-qa-2026-09-30/agent-run-events.json` | R-NX-09 解析后事件序列（13,204 事件） |
| `artifacts/nexent-platform-acceptance/evidence/llm-qa-2026-09-30/agent-run-tools.json` | R-NX-09 工具调用轨迹（31 次调用、13 个唯一工具） |
| `artifacts/nexent-platform-acceptance/evidence/llm-qa-2026-09-30/agent-run-summary.json` | R-NX-09 运行摘要（步骤数、进度、最终回答） |
| `artifacts/nexent-platform-acceptance/evidence/llm-qa-2026-09-30/agent-publish.json`、`agent-versions.json` | R-NX-09 发布版本 4（`v0.2.0-seasight-governance-llm`）与版本列表 |
| `artifacts/nexent-platform-acceptance/evidence/llm-qa-2026-09-30/nexent-console-home.png`、`nexent-console-newchat.png` | R-NX-09 本地 Nexent 控制台智能体可见性与新建对话界面截图 |
| `artifacts/nexent-platform-acceptance/hosted-2026-09-30-target-blocked.yaml` | R-NX-07 `blocked`：私网环境/网关已建、Target 0/10 因账号欠费禁用、`AgentArts.03002206` |
| `artifacts/nexent-platform-acceptance/evidence/hosted-2026-09-30-private-gateway-target-blocked.png` | R-NX-07 私网网关 Target 禁用界面截图 |
| `artifacts/nexent-platform-acceptance/evidence/recheck-2026-09-29-with-data.json` | 灌数据后工具调用返回 total=4 |
| `artifacts/nexent-platform-acceptance/evidence/recheck-2026-09-29-tool-call.json` | 单次工具调用轨迹 |
| `artifacts/nexent-platform-acceptance/evidence/hosted-2026-09-29-mcp-tools-21.png/json` | 托管平台 MCP 详情页 21 工具清单 |
| `artifacts/nexent-platform-acceptance/evidence/hosted-2026-09-29-tunnel-tools.json` | 公网端点 MCP 初始化与工具列表 |
| `artifacts/nexent-platform-acceptance/evidence/hosted-2026-09-29-tool-call.json` | 公网端点真实只读调用返回 total=4 |
| `artifacts/nexent-platform-acceptance/evidence/agent-run-*.json` | Agent 创建、绑定、发布、版本、调用关系接口真实返回 |
| `artifacts/nexent-platform-acceptance/evidence/agent-run-export.zip` | Agent 配置与绑定 Skills 导出物 |
| `artifacts/nexent-platform-acceptance/evidence/*.png` | MCP 注册、工具面、Skills 导入、审批墙截图 |
| `docs/competitions/huawei-agentarts-vpc-target-runbook.md` | R-NX-08 充值后 VPC Target、Agent 绑定与完整 Skill 问答执行手册 |
| `artifacts/nexent-platform-acceptance/hosted-skill-qa.template.yaml` | R-NX-08 完成后的结构化验收登记模板（不写真实令牌） |

随附说明需注明：以上包含三类证据。①**本地官方源码部署**：MCP 复验
与完整 LLM Skill 问答（R-NX-03/R-NX-09，2026-09-30）；②**华为托管平台
（AgentArts）**：MCP 注册、21 工具加载、公网端点调用（R-NX-05），Agent
创建与 DeepSeek 模型配置（R-NX-06），5 个 Skill 已导入（R-NX-07）；
③**托管平台完整 Skill 问答仍未跑通**：私网环境与网关已建，但华为云
账号欠费使“创建 Target”禁用（Target 0/10，R-NX-07 blocked），解除欠费后
按 runbook 执行。不把准备手册、本地复验或公网隧道写成平台验收。

### 3.4 标准体系映射

| 文件 | 说明 |
| --- | --- |
| `docs/competitions/standard-code-mapping.md` | `standard_codes` 到规范名称、条款、来源状态的映射表；未取得原文的规范写“待获取真实规范条款” |

## 四、示例问答轨迹截图（材料 2）

当前状态：

- R-KN-04：已采集本地知识域前端（问题 → 检索 → 决策 → 证据链，2 张截图 +
  API JSON）。该轨迹为 `hop_count=0` 的直接资产引用检索，不表述为多跳路径问答。
- **R-KN-05（2026-10-23 新增）：跨文档多跳实例已采集**。同一问题在已发布本体上
  命中 6 条，其中 3 条 `hop=2`（路径如“泡沫垃圾 [触发] → 岸线巡查 [生成] →
  打捞任务”）；决策证据链 6 条证据覆盖 hop=0/1/2 三档、引用 6 份不同资产版本。
  截图与 API 轨迹见 `artifacts/knowledge-qa-trace-multihop/`
  （采集脚本 `scripts/knowledge_qa_trace_capture.mjs`，输出目录可用
  `SEASIGHT_TRACE_OUT_DIR` 指定）。口径：确定性检索-推理链路、演示资产、
  E1/E2；非 LLM 生成式问答，不得表述为真实脱敏数据或现场验证。
- R-NX-09（2026-09-30 新增）：**本地官方源码部署 Nexent 控制台完整 Skill 问答
  已跑通**。Agent 版本 4 绑定 21 个 Oceanus MCP 只读工具与 5 个 Skill；
  `POST /agent/run` SSE HTTP 200、8 步、31 次工具调用、13 个唯一工具、
  最终回答 2,777 字，无 run error。已保存控制台截图
  （`nexent-console-home.png`、`nexent-console-newchat.png`）与完整 SSE/工具轨迹。
  本次问题经 `read_skill_md` 实际加载 4 个 Skill（`policy-evidence-qa`、
  `marine-event-assessment`、`dispatch-work-order-orchestration`、`decision-trace-audit`），
  第 5 个 `cross-document-decision` 已绑定但未被该问题触发。
- **仍缺**：华为 AgentArts 托管平台内的完整 Skill 问答截图。托管平台已创建
  Agent 并配置 DeepSeek 模型（R-NX-06）、导入 5 个 Skill 并完成公网端点只读调用
  （R-NX-05/R-NX-07）。2026-10-02 已定位并修复真实根因——Skill 要求智能体绑定在
  `network_mode=VPC` 的环境上，而环境在创建时固定、创建后不可改，因此原公网环境
  智能体上必然报 `AgentArts.03002206`；已在私网环境新建同配置智能体
  （`seasight-governance-agent-vpc`）并打通官方 Managed Agents WebSocket 调用通道
  （收到 `connection.ack`，平台日志见 `模型调用完成 status=success`）。
  **当前阻断**为华为云账号被冻结（全站 “account has been suspended”），
  解除后按 `hosted-skill-qa-2026-10-02.yaml` 的 `resume_command` 直接复跑，
  届时登记 R-NX-08 为完成态。

目标（Nexent 平台内示例问答）：至少一组“问题 → 检索 → 答案 → 引用”完整
对话截图，运行 `policy-evidence-qa` 或 `cross-document-decision` Skill。

前置条件：

- 本地 Nexent 已注册 Oceanus MCP 并导入 5 个 Skills（见 R-NX-02/R-NX-03）；
- 本地官方源码部署已创建并发布 Agent，绑定 5 个 Skill 与 21 个 MCP 工具
  （见 R-NX-04）；
- 后端已灌入知识域演示数据（total=4）；
- 有可用的只读出站账号 `nexent_viewer`。
- 华为托管平台私网环境、网关、MCP 与 5 个 Skill 已就绪（R-NX-07）；
- 华为云账号欠费已解除，且存在 `vpc-seasight` 内可达的 `/mcp` endpoint；
- 按 `docs/competitions/huawei-agentarts-vpc-target-runbook.md` 创建 Target 并绑定 Agent。

采集步骤：

1. 在 Nexent 中打开 `policy-evidence-qa` Skill，输入示例问题；
2. 截图：Skill 调用前界面、检索工具调用轨迹、最终答案与引用；
3. 截图保存到 `artifacts/nexent-platform-acceptance/evidence/qa-*.png`；
4. 把截图路径登记进设计说明文档和本清单；
5. 若本地环境不可用，记录为待办，不写“已采集”。

本地与托管平台分别归档：本地 Nexent 截图与 SSE/工具轨迹已存于
`artifacts/nexent-platform-acceptance/evidence/llm-qa-2026-09-30/`（R-NX-09）；
托管平台截图采集完成后另存为 `evidence/hosted-*-qa-*.png` 并登记 R-NX-08。

## 五、打包结构建议

整包可一键重建：`python scripts/package_huawei_track3_submission.py`。该脚本会先重建
两个 Word，再按下列结构把证据重命名归位到
`dist/huawei-ict-track3-submission/`，对暂存内容跑密钥扫描，最后产出
`dist/huawei-ict-track3-submission.zip`（构建产物，不入库）。缺任一源文件或密钥
扫描命中时脚本非零退出，不会静默产出残缺包。

```text
huawei-ict-track3-submission/
  01_开发设计文档.docx
  02_Nexent智能体设计说明.docx
  03_附送文件说明.md
  04_示例问答截图/
    R-KN-04_01-检索结果-本体图检索与引用.png
    R-KN-04_02-决策证据链-资产版本引用.png
    R-KN-05_01-跨文档多跳检索结果-2跳路径.png
    R-KN-05_02-决策证据链-多跳证据引用.png
    R-NX-09_01-nexent-console-home.png
    R-NX-09_02-nexent-console-newchat.png
    （托管平台完整问答截图待 R-NX-08 补入）
  05_证据包/
    R-KN-01_latest.json
    R-KN-02_ontology-eval.json
    R-KN-03_incremental-eval.json
    R-KN-04_knowledge-qa-trace.json
    R-KN-05_knowledge-multihop-trace.json
    R-OD-01_open-data-eval.json
    R-OD-02_open-data-e2e.json
    R-OD-03_real-industry-dataset.json
    open-data-eval_corpus_manifest.json
    R-NX-03_recheck.yaml
    R-NX-04_agent-create.yaml
    R-NX-07_blocked.yaml
    R-NX-09_recheck.yaml
    R-MG-01_skill-migration.json
    evidence/
      llm-qa-2026-09-30/       # R-NX-09 完整 SSE/事件/工具轨迹摘要
  06_标准映射表.md
  08_演示视频/
    探海灵眸Oceanus_演示视频_华为ICT赛道三_20261115.mp4   # 赛道三专版 1080p 4:40(2026-11-15,实拍+实测数据页)
    _旧版跨赛复用_20261024_4分39秒.mp4   # 旧跨赛复用版备份
  integrations/nexent/        # MCP 与 Skills 源码
  artifacts/nexent-mcp-openapi.json
```

提交前必须：

- [ ] `python scripts/check_claims.py --root .` 退出码 0；
- [ ] 公开仓库隐私扫描通过（若提交到 GitCode/GitHub）；
- [ ] 材料中不出现未脱敏真实数据、真实联系方式和未公开证据；
- [ ] 托管平台完整 Skill 问答截图若未完成，材料中明确写“托管平台完整
      Skill 问答待私网环境 + 私网可访问 MCP endpoint 就绪后补充”（公网
      环境不支持 Skill）。
- [ ] 公开开放数据替代评测（R-OD-01）在材料中标注“非真实脱敏行业数据”。
- [ ] 若华为云账号欠费已解除，按 `huawei-agentarts-vpc-target-runbook.md` 完成 R-NX-08；
      完成前继续使用 R-NX-07 `blocked` 口径，完成后再改材料状态。

### 5.1 最近一次构建档案

- 构建时间：2026-10-23（Asia/Shanghai，同日第三次构建，最终版）
- ZIP：`dist/huawei-ict-track3-submission.zip`（29.46 MB / 42 entries）
- SHA256：`2f1762f9756d1074…`（完整值见 `artifacts/huawei-track3-submission/latest.json`）
- 暂存目录：`dist/huawei-ict-track3-submission/`
- 校验：密钥扫描 clean；宣称门禁 `check_claims.py` 退出码 0（自证通过）；
  全量 pytest 1374 通过 / 17 跳过 / 0 失败（根 `conftest.py` 修复收集污染后，
  1391 项收集）；两份 Word 自更新后底稿重建
- 边界：整包就绪不等于托管平台 Skill 问答完成；R-NX-07 仍为 `blocked`，
  必须按 runbook 完成 R-NX-08 后再刷新材料 2、附件说明 §4.3 与整包。
  演示视频已于 2026-11-15 重制为赛道三专版(实拍+实测数据页,含 R-KN-09/10/11 与托管存档环节)；旧版仅作备份，
  重跑打包脚本即可。

## 六、变更记录

| 日期 | 变更 | 操作人 |
| --- | --- | --- |
| 2026-10-24（四） | 文档字体统一（h3 小标题西文由 Times New Roman 归入黑体；正文宋体/Times New Roman、代码 Consolas 审计确认 0 个失控 run）；两张架构图重排：画布从 12in 缩至 7.2in（贴合 15.5cm 页宽、缩放 85%），文字精简、字号放大、箭头正交化（消除原稿文字溢出与虚线交叉） | liyongxiang |
| 2026-10-24（三） | 开发设计文档冲击国奖级补强：新增评审导览表（赛题关键词→落点→证据）、数据资产表、R-KN-05 逐步轨迹表、进化机制证据表、代码规模表（322 文件/11 万行）与贝叶斯校准代码片段；新增两张自绘架构图（`scripts/make_huawei_ict_doc_figures.py` → `artifacts/doc-figures/`，总体架构 + 运行时生命周期与三条进化回路）；**新增初赛代码附件**（模板标注“必选”）：`scripts/package_huawei_ict_code_attachment.py` → `dist/huawei-ict-code-attachment.zip`（4,990 文件 / 10.25MB，密钥扫描 + 宣称门禁双清，打包时对演示口令做 `<DEPLOYMENT-SECRET>` 占位脱敏、仓库原件不动）；全文 19 页逐页视觉核验通过 | liyongxiang |
| 2026-10-24（二） | 修复开发设计文档截图准确性：原“图 1 控制台”实为未登录欢迎弹窗（R-NX-09 采集脚本在登录前截了首页）——重新登录本地 Nexent 截取登录态开始问答页与 DeepSeek 模型配置页（`artifacts/nexent-platform-acceptance/evidence/console-fresh-2026-10-24/`，图注与图面严格对齐，问答运行数据只在文字引 R-NX-09 轨迹）；全文 16 页逐页视觉核验通过（无未登录图、无破版、无占位残留） | liyongxiang |
| 2026-10-24 | 新增 R-OD-03 真实公开行业监测数据接入：NOAA NCEI 海洋微塑料数据集（22,530 行 / 1986–2023 / 26 国家/地区，逐条 DOI）下载入库（`scripts/fetch_noaa_microplastics.py` + `artifacts/real-industry-data/`）并接入知识域评测（`scripts/real_dataset_knowledge_e2e.py`，决策证据链 4 条）；初赛开发设计文档按官方模板重写为真实项目内容并嵌入团队合照与 3 张真实截图（`scripts/build_huawei_ict_final_docx.py`，输出至提交目录·优化版）；R-OD-03 证据纳入打包清单 | liyongxiang |
| 2026-10-23（二） | 新增 R-OD-02 真实公开语料端到端闭环（`scripts/open_data_knowledge_e2e.py` + `artifacts/open-data-e2e/latest.json`：8 份生态环境部公开文件 → 30 节点/47 关系 → 发布 → 多跳检索 9 命中 → 决策 5 证据）；修复根测试收集污染（新增根 `conftest.py` collect_ignore_glob，派生副本目录不再进入 pytest 收集，收集恢复 1391 项）；R-OD-02 纳入打包清单 | liyongxiang |
| 2026-10-23 | 采集并登记 R-KN-05 跨文档多跳实例（`artifacts/knowledge-qa-trace-multihop/`，hop=0/1/2 三档证据，采集脚本支持 `SEASIGHT_TRACE_OUT_DIR`）；打包清单纳入 R-KN-05 与 `07_演示视频/`（ffmpeg 转码 206MB→29MB）；宣称门禁恢复退出码 0（`check_claims.py` 排除派生副本目录 + 修正 13 处技术性“已部署”等措辞，自证 `selftest_evidence_gate.py` 通过）；整包重建（41 entries / 29.44 MB / SHA256 `4efb6fea…`）；R-NX-08 仍 blocked（账号冻结，唯一 user 侧待办） | liyongxiang |
| 2026-09-30 | 一键打包复验成功：37 files、0.70 MB、密钥扫描 clean；新增构建档案 `artifacts/huawei-track3-submission/latest.json`（ZIP SHA256 `bcb79f…`）；托管平台完整 Skill 问答仍受账号欠费阻塞 | WP-15 |
| 2026-09-30 | 新增【材料 3】独立提交件 `docs/competitions/huawei-ict-track3-attachment-guide.md`（MCP / Skill / Agent 配置与平台验收 / 知识库与评测四类随附文件逐项说明、证据等级、适用边界、提交前自检）；新增 `scripts/package_huawei_track3_submission.py` 一键打包（重建两个 Word → 重命名归位证据 → 密钥扫描 → 产出 ZIP）；材料 3 状态改为“独立提交件已生成” | WP-15 |
| 2026-09-30 | 新增【材料 2】独立提交件：`项目文档/华为ICT赛道三_Nexent智能体设计说明.docx`（底稿 `docs/competitions/huawei-ict-track3-agent-design.md`，十章），覆盖整体设计思路、Agent 配置完整细节（模型 / 工具 / 知识库 / 调用关系图）、Skill 分层编排、调试迭代经验、示例问答截图索引、随附文件说明、托管平台状态与恢复路径、诚实边界；材料 2 状态由“成册”改为“独立提交件已生成”，打包章节补两个 Word 的重建命令 | WP-15 |
| 2026-09-29 | 建立提交材料打包清单、随附文件说明与截图采集步骤 | WP-15 |
| 2026-09-30 | 登记 R-NX-09 本地官方源码部署完整 LLM Skill 问答（版本 4、21 工具 / 5 Skill、HTTP 200、8 步、31 次调用）；第四章改为“本地已跑通、托管平台仍缺”口径，打包结构补入 R-NX-09 证据与 R-NX-07 blocked 登记 | WP-15 + liyongxiang |
| 2026-09-30 | 新增充值后 VPC Target runbook 与 R-NX-08 模板；材料 2/3.3/四/五增加私网完整 Skill 问答的恢复路径 | WP-15 + liyongxiang |
| 2026-09-29 | 登记 R-KN-02 本体评测产物、标准映射表、开发设计文档 Word 路径 | WP-15 |
| 2026-09-29 | 登记 R-NX-04 Agent 配置/发布/调用关系/导出证据，更新材料 2 状态为“缺问答截图” | WP-15 |
| 2026-09-29 | 登记 R-NX-05 华为托管平台 MCP 注册、21 工具加载与公网端点真实只读调用证据 | WP-15 |
| 2026-09-29 | 登记 R-KN-03 增量维护对比、R-MG-01 多行业迁移验证，更新材料 5 状态与打包结构 | WP-15 |
| 2026-09-29 | 登记 R-KN-04 示例问答轨迹（本地知识域前端，hop=0 直接引用，非多跳），更新材料 2 状态与打包结构 | WP-15 + liyongxiang |
| 2026-09-29 | 登记 R-OD-01 公开开放数据替代评测（生态环境部 8 份公开通知，E1，非真实脱敏），更新材料 6 状态 | WP-15 + liyongxiang |
| 2026-09-29 | 登记 R-NX-06 华为托管平台 Agent 创建、DeepSeek 模型配置与公网环境 Skill 限制，更新材料 2/3.3/四/五/提交前检查 | WP-15 + liyongxiang |
