# 申报材料模块：华为技术运用

> 版本：1.2 ｜ 日期：2026-09-29
> 用法：本节可直接作为申报书"技术实现 / 技术选型 / 生态契合"章节的正文，
> 或作为答辩 PPT 中"华为技术运用"一页的底稿。
> 配套材料：`huawei-tech-matrix.md`（纽带矩阵）、`huawei-ascend-modelarts.md`（接入说明）
> 配套门禁：`python scripts/check_claims.py --root .`（必须退出码 0）

---

## 一、技术选型说明

Oceanus 面向县域海漂垃圾治理的"感知—决策—执行"闭环。选型时对齐了三条约束：
**边缘算力受限**、**政务侧数据不出域**、**决策过程必须可审计**。
华为技术栈在这三条上与项目需求同向：

- **边缘与模型服务分层** → 检测推理做成独立服务，加速后端可替换（昇腾 Atlas / CANN 路径）；
- **模型调用协议标准化** → 规划器采用 OpenAI 兼容客户端，可指向 ModelArts 在线服务；
- **能力以标准协议暴露** → 领域认知能力以 MCP（Model Context Protocol）工具面 + Skills 形式对外，
  由华为 ModelEngine Nexent 承载编排。

---

## 二、已集成的华为技术（实线）

### 2.1 ModelEngine Nexent：领域认知智能体编排

**已集成，已通过协议级验收与本地平台侧验收。**

| 集成点 | 实现 | 证据位置 |
| --- | --- | --- |
| MCP 工具面 | 默认注册 **21 个只读工具**；开启写入开关后为 **32 个** | `integrations/nexent/mcp_server/server.py` |
| Skills 模板 | 5 个领域工作流：政策证据问答、事件研判、跨文档决策、工单编排、决策轨迹审计 | `integrations/nexent/skills/` |
| 出站认证 | 最小权限账号登录取短期令牌，到期前自动刷新；401 时重登并只重试一次 | `integrations/nexent/README.md` |
| 传输方式 | stdio（本地）+ Streamable HTTP / SSE（容器或跨主机） | 同上 |
| 权限边界 | 只经 `/api/v1` 公开接口访问；不导入后端 ORM、不直连数据库 | 同上 |
| 协议级验收 | 未认证拒绝、MCP 初始化、工具面枚举、5 个 Skills 结构校验、模拟令牌刷新 | `make nexent-acceptance`；验收产物 `artifacts/nexent-acceptance/latest.json` |
| 平台侧验收 | 本地 Nexent v2.6.1 注册 MCP、加载 21 个工具面、导入 5 个 Skills、调用 `knowledge_list_assets` 成功 | `artifacts/nexent-platform-acceptance/`（2026-09-28） |

**平台侧验收口径**：已完成的本地平台侧验收只证明 Oceanus MCP 能在该
Nexent 版本上完成注册、Skills 导入和被调用；2026-09-29 已以本地官方源码部署
内置 suadmin 完成复验（R-NX-03），见 `artifacts/nexent-platform-acceptance/recheck-2026-09-29.yaml`。
同日华为托管平台（AgentArts）MCP 注册与公网端点真实只读调用完成并登记
R-NX-05，托管平台已创建 Agent 并配置 DeepSeek 模型（R-NX-06）；公网环境
不支持 Skill（平台 UI 明确提示），完整 Skill 问答需私网环境 + 私网可访问
MCP endpoint 后验收。协议级验收不能替代平台侧验收，平台侧验收也不等于
海域部署验证或任何感知精度证据。

2026-09-29 同日登记 R-NX-04：在本地官方源码部署中创建并发布
`seasight-governance-decision-agent`，绑定 5 个 Skill 与 21 个 MCP 工具，
调用关系 API 返回 21 个 MCP 工具并导出 Agent 配置 ZIP；未配置 LLM，
未跑通完整问答，非华为托管平台验收。登记见
`artifacts/nexent-platform-acceptance/agent-create-2026-09-29.yaml`。

知识域演示数据灌入后，同一入口复验 `knowledge_list_assets` 返回非空资产列表
（total=4），轨迹见
`artifacts/nexent-platform-acceptance/evidence/recheck-2026-09-29-with-data.json`；
复验仍为本地官方源码部署，不是华为托管平台复验。

证据已放入 `artifacts/nexent-platform-acceptance/`：

```text
artifacts/nexent-platform-acceptance/
  latest.yaml                 # 本次验收的结构化记录
  evidence/
    mcp-registered.png        # 租户侧 MCP 注册完成界面
    mcp-registered.json       # MCP 注册记录（已去除令牌字段）
    mcp-tools-21.png          # 编辑弹窗中加载出的 21 个工具
    mcp-tools-21.json         # 工具列表响应
    skills-imported.png       # Skills 导入完成界面
    skills-list-5.json        # 5 个已导入 Skills 清单
    skills-policy-evidence-qa.json
    tool-call-trace.json      # knowledge_list_assets 调用返回 200
```

`latest.yaml` 建议结构：

```yaml
acceptance:
  date: "2026-09-28"
  platform_version: "Nexent v2.6.1"
  operator_account: "suadmin@nexent.com / seasight.acceptance@nexent.com"
  mcp_transport: "streamable-http"
  endpoint: "http://host.docker.internal:8100/mcp"
  invoked_tools:
    - "knowledge_list_assets"
  skills_imported:
    - "policy-evidence-qa"
    - "marine-event-assessment"
    - "cross-document-decision"
    - "dispatch-work-order-orchestration"
    - "decision-trace-audit"
  result: "success"
  evidence_files:
    - "mcp-registered.png"
    - "mcp-registered.json"
    - "mcp-tools-21.png"
    - "mcp-tools-21.json"
    - "skills-imported.png"
    - "skills-list-5.json"
    - "skills-policy-evidence-qa.json"
    - "tool-call-trace.json"
  reviewed_by: "liyongxiang"
  review_note: "平台侧验收；不是海域验证，不代表检测精度"
```

最小权限只读账号在 backend 容器内创建（生产环境先 `make prod-create-admin`）：

```bash
SEASIGHT_API_PASSWORD=<随机密码> python scripts/create_nexent_service_account.py \
  --username nexent_viewer --role viewer
```

口径：平台侧验收记录只证明「Oceanus MCP 能在该 Nexent 版本上完成注册、
Skills 导入和被调用」。它不等于海域部署验证，也不代表任何感知精度或
现场治理效果证据。

---

## 三、架构就绪的技术纽带（虚线）

以下三项**不写"已适配"，只写"架构与配置已就绪、待验证"**。

### 3.1 昇腾 Atlas + CANN：推理后端可替换

- 检测推理服务在启动时自动探测可用执行提供者，按 GPU 优先、CPU 兜底装配，
  并把实际生效的 provider 暴露在健康检查里；
- 模型加载失败时进入 `unavailable` 并失败关闭，不自动伪造检测结果；
  只有人工显式设置 `AI_ALLOW_STUB=true` 才允许带标识的接口调试模式；
- ONNX 导出脚本已按静态形状、固定 batch、简化图的方式导出，具备进入 ATC 转换的前置条件。

**接入路径与风险点**见 `huawei-ascend-modelarts.md` §一（含 ATC 命令示例、
`CANNExecutionProvider` 装载方式、Atlas 边缘盒拓扑、检测头算子风险登记）。
**未在昇腾硬件上实测。**

### 3.2 ModelArts 模型服务：配置级兼容

- 规划器为 OpenAI Chat Completions 兼容客户端，服务地址、密钥、模型名三项均通过环境变量注入；
- 模型不可用 / 超时 / 输出不合 schema / 输出越权四类情况下，
  规划器回落到确定性规则规划器，并返回结构化回落原因（**该行为已实现且有单元测试**）。

**配置示例与最小验证步骤**见 `huawei-ascend-modelarts.md` §二。**未实际调用过 ModelArts。**

### 3.3 鲲鹏 arm64 / openGauss：迁移可行性

- **鲲鹏**：基础镜像为官方多架构镜像，依赖链无 x86 专有编译产物，
  数据库 / 缓存 / 消息中间件均有 arm64 官方镜像。**未在鲲鹏服务器上执行过编排验证。**
- **openGauss**：对象关系映射层为 SQLAlchemy、迁移工具为 Alembic，具备方言抽象；
  但**当前初始 schema 依赖 PostGIS 空间扩展**（`backend/db/init/01_schema.sql`，
  含 4 处 `geometry(Point, 4326)` 与网格聚合查询），openGauss 不提供 PostGIS。
  因此该项的准确表述是：**可作为替代方向评估；空间数据层需先行改造；未实测。**

---

## 四、与赛题要求的对应关系

| 赛题方向 | 本项目实现 | 证据位置 | 虚实 |
| --- | --- | --- | --- |
| 多模态异构数据统一识别与资产标识 | 支持 document / table / image / event / telemetry / dataset 六类资产，资产身份稳定、内容按版本追加并记录哈希 | `backend/app/services/knowledge.py` | 实线 |
| 低资源知识图谱本体半自动构建 | 从指定资产版本抽取候选节点与关系；候选默认未审核，**不冒充模型准确率** | `KnowledgeService.extract_ontology` | 实线 |
| 检索—推理双驱动执行流 | 已发布本体存在时执行带路径的多跳检索；无可用本体时明确回退普通检索 | `KnowledgeService.search` | 实线 |
| 决策链路可追溯 | 检索结果携带资产版本、节点、关系、跳数、引用；决策轨迹按顺序固化证据 | `KnowledgeService.create_decision` | 实线 |
| 集成 MCP 与 Skills | 见 §二 2.1 | `integrations/nexent/` | 实线 |
| 智能体可在 Nexent 上运行 | 标准 MCP 工具面 + Skills 模板 + 后端公开接口；本地 Nexent v2.6.1 已注册并真实调用 | `integrations/nexent/`、`artifacts/nexent-platform-acceptance/` | **已完成（2026-09-28，本地平台侧）** |
| 边缘推理国产化算力 | 推理后端可替换架构 | `backend/app/services/ai/server.py` | **虚线** |
| 模型服务云化 | OpenAI 兼容配置级切换 | `backend/app/services/agents/model_adapter.py` | **虚线** |

---

## 五、下一步验证计划

按"每条虚线各有一个明确的第一动作"编排，避免写成无主的愿望清单：

| 序号 | 动作 | 产出物 | 完成判据 |
| --- | --- | --- | --- |
| 1 | 在昇腾实机装载 CANN 版推理运行时，跑通一节中的 ATC→om→推理链路 | 转换记录 + 前后对比 | 健康检查返回的 provider 为 CANN，且同一输入检测结果与 CPU 一致 |
| 2 | 在 ModelArts 上部署一个在线服务并真实调用一次规划器 | 调用记录（日期 / 模型名 / 延迟） | 规划结果 `source="model"` 而非 `rule_fallback` |
| 3 | 在鲲鹏机型上执行一次完整容器编排 | 编排日志 | `make prod-up` 全服务健康 |
| 4 | 评估 openGauss 替换时空间数据层的改造方案 | 改造方案与工作量评估 | 明确 PostGIS 三条依赖路径的替代设计 |
| 5 | 本地 Nexent v2.6.1 平台侧已完成（2026-09-28，见 §二 2.1）；2026-09-29 本地官方源码部署复验完成（R-NX-03）；Agent 配置/发布/调用关系登记 R-NX-04；若赛题最终以官方托管平台为准，用华为托管平台账号复验（公测已于 2026-09-29 通过） | `artifacts/nexent-platform-acceptance/recheck-2026-09-29.yaml` + `agent-create-2026-09-29.yaml`（截图 + JSON + 真实工具调用返回） | 由 Nexent 侧发起的一次只读工具调用成功返回 |

---

## 六、答辩三问标准话术

### 问 1：「华为技术用了哪些？」

> ModelEngine Nexent 是实际集成的一条：领域认知能力以 MCP 工具面暴露，
> 默认 21 个只读工具、开启写入开关后 32 个，另有 5 个 Skills 模板，
> 出站令牌自动刷新，已通过协议级验收，这条命令可以在代码仓库里复现。
> 昇腾、ModelArts、鲲鹏这三条是架构与配置层面已经就绪的纽带——
> 检测推理的后端可替换、规划器的服务地址可切换、容器基础镜像是多架构的，
> 但都还没有在目标硬件上实测，所以材料里写的是"待验证"而不是"已适配"。

### 问 2：「昇腾跑过吗？」

> 没有跑过，这一点我们不绕。我们交付的是**可迁移的架构与接入说明**：
> ONNX 导出已经按静态形状和固定 batch 准备，ATC 转换命令、
> `CANNExecutionProvider` 的装载方式、Atlas 边缘盒的部署拓扑都已写成材料，
> 连检测头算子在跨平台转换中的风险点也登记了。
> 昇腾验证是我们下一步的产教合作计划，不是已经完成的工作。

### 问 3：「换成华为云行不行？」

> 模型调用这一层可以。规划器是 OpenAI 兼容客户端，
> 地址、密钥、模型名三项都是环境变量，指向 ModelArts 在线服务是配置动作，
> 不涉及改代码。而且回落护栏已经实现并有单元测试：
> 模型不可用、超时、输出不合格式或越权时，系统回落到确定性规则规划器，
> 并给出结构化的回落原因——现场可以把地址指到一个不可达的地方，
> 系统照样出派单方案。至于数据库换成 openGauss，我们不会说"改个连接串就行"：
> 当前 schema 用了 PostGIS 做空间聚合，openGauss 不提供这个扩展，
> 空间数据层要先改造，这是我们评估过的结论。

---

## 七、口径红线自查（写材料与上台前逐条对）

| 可以写 | 不可以写 | 原因 |
| --- | --- | --- |
| 已集成、已通过协议级验收（Nexent） | 华为官方认证 / 生产级 SLA | "可接入"不等于认证 |
| 架构就绪、待验证（昇腾 / 鲲鹏） | 已在昇腾运行 / 已完成鲲鹏适配 | 无实机记录 |
| 配置级兼容（ModelArts） | 已接入华为云 / 已跑通 | 无实际调用记录 |
| 回落行为已实现且有单元测试 | 模型已上线服务 | 回落的是规则规划器，不是模型 |
| openGauss 可作替代方向评估 | openGauss 可平滑迁移 | PostGIS 依赖未解决 |
| 感知为 OpenCV 传统视觉冷启动方案 | 检测精度 xx% / 已训练模型 | 独立测试集为空，指标不可报告 |
| 合成 / 模拟链路已闭环 | 真实海况验证通过 | 未取得真实海域数据 |

> 本表的"不可以写"一列由 `scripts/check_claims.py` 的 10 条红线规则覆盖，
> 提交前请执行：`python scripts/check_claims.py --root .`，退出码必须为 0。
