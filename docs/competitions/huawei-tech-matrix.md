# Oceanus × 华为技术纽带矩阵

> 版本：1.1 ｜ 日期：2026-11-15（依据 R-NX-08 / R-NX-10 / R-MA-01 收窄虚实口径）
> 上位口径：`docs/evidence-claim-policy.md`（证据分级与宣称纪律）、
> `docs/competitions/huawei-nexent.md`（Nexent 赛题适配说明）
> 配套门禁：`python scripts/check_claims.py --root .`（必须退出码 0）
>
> 本文用途：在答辩、申报书与现场提问中，**用一份不越级的材料说明本项目和华为技术的关系**。
> 每条"实线"附代码证据；每条"虚线"必须能在字面上看出"尚未在真机验证"。

---

## 一、一句话口径

Oceanus 与华为技术的结合是**一实三虚**：

- **实线一条**：ModelEngine Nexent —— 已集成，已通过协议级验收、本地平台侧验收，
  并于华为托管平台内完成完整 Skill 问答（R-NX-08）与平台内 MCP 真实调用
  （R-NX-10，见 §四第 1 行）。
- **虚线三条**：昇腾 Atlas + CANN、ModelArts 模型服务（自管部署路径）、鲲鹏 arm64 / openGauss ——
  **架构与配置层面已就绪，尚未在目标硬件或目标云上实测**。
- **半实半虚**：ModelArts MaaS 共享端点推理调用已实测（R-MA-01，GLM-5.3/GLM-5.2
  真实 Chat Completions 调用成功）；"调用云端托管推理"**不代表** Ascend 裸机装载
  CANN、ATC 转换或鲲鹏运行验证。第 3 行的虚线口径据此收窄。

虚实以**证据等级**划分，不以叙事需要划分。凡本文写"虚线"的，现场被追问时标准答复是
"架构已就绪、验证在下一步计划"，而不是"已经跑过"。

---

## 二、纽带矩阵

| # | 项目侧能力 | 华为产品 | 虚实 | 证据位置 | 现有可验收方式 |
| --- | --- | --- | --- | --- | --- |
| 1 | 领域资产认知、多跳检索、决策证据固化；以 MCP 工具面 + Skills 供外部智能体编排 | ModelEngine Nexent | **实线**：已集成，已通过协议级验收与本地平台侧验收 | `integrations/nexent/mcp_server/server.py`（21 个只读工具常驻 + 11 个写入工具按 `SEASIGHT_MCP_ALLOW_WRITES` 注册，合计 32）；`integrations/nexent/skills/`（5 个 `SKILL.md`）；`integrations/nexent/README.md`；平台侧验收产物 `artifacts/nexent-platform-acceptance/` | `make nexent-check`、`make nexent-acceptance`、`artifacts/nexent-platform-acceptance/capture-ui-evidence.cjs` |
| 2 | 检测模型服务化（HTTP 推理、模型版本追溯、热加载） | 昇腾 Atlas + CANN | 虚线：CPU ONNX 已实测，CANN 待验证 | `backend/app/services/ai/server.py`（onnxruntime 多 provider 探测：`TensorrtExecutionProvider` → `CUDAExecutionProvider` → `CPUExecutionProvider`）；`ml/scripts/export_onnx.py`（ONNX 导出）；`ml/models/model_manifest.json`（严格契约） | 交付 ONNX 在 CPU Runtime 的加载、推理和后端代理已验收，证据见 `artifacts/model-validation/`；CANN 路径见 `huawei-ascend-modelarts.md` |
| 3 | LLM 规划器（事故研判 / 派单方案生成） | ModelArts 模型服务（OpenAI 兼容协议） | **半实半虚**：MaaS 共享端点调用已实测（R-MA-01）；自管部署/规划器指向未实测 | `backend/app/services/agents/model_adapter.py`（`OpenAICompatibleModelClient`：`base_url` + Bearer `api_key`，超时与错误分类）；`.env.example`（`AGENT_MODEL_ADAPTER_ENABLED` / `AGENT_MODEL_BASE_URL` / `AGENT_MODEL_API_KEY` / `AGENT_MODEL_NAME`）；`artifacts/modelarts-maas-eval/latest.json`（R-MA-01 实测轨迹） | `backend/tests/test_agent_model_adapter.py`（含模型不可用时的回落行为）；MaaS 端点真实推理复现方式见 §四第 3 行 |
| 4 | 全栈容器化迁移到 arm64 节点 | 鲲鹏 | 虚线：容器迁移说明 | `backend/Dockerfile`（`FROM python:3.11-slim`，官方多架构基础镜像）；`docker-compose.prod.yml`（postgres / redis / emqx / minio / backend / ai-service / nexent-mcp / frontend） | 现状在 x86 主机上通过 `make prod-up` 编排；**arm64 未实测** |
| 5 | 主库替代（关系型 + 空间数据） | openGauss | 虚线：可行性评估，**存在明确改造点** | `backend/db/init/01_schema.sql`（`CREATE EXTENSION IF NOT EXISTS postgis`；`location geometry(Point, 4326)` 等 4 处空间列）；模型层用 `geoalchemy2.Geometry`；`JSONB` 已用 `.with_variant(JSON, "sqlite")` 做方言回落 | 现状：PostgreSQL 16 + PostGIS。**openGauss 不提供 PostGIS**，迁移前必须替换空间数据层，详见 §四第 5 行 |

## 三、架构图

实线 = 已集成并在本仓库可复现；虚线 = 架构与配置已就绪、尚未在目标硬件或目标云实测。

```text
                    ┌────────────────────────────────────────────────────┐
                    │        ModelEngine Nexent          【实线】         │
                    │  MCP 32 工具（21 只读常驻 + 11 写入按开关注册）      │
                    │  5 个 Skills 模板 · 出站令牌自动刷新                │
                    └───────────────────┬────────────────────────────────┘
                                        │  MCP：stdio / streamable-http
                                        ▼
   ┌──────────────────────────── Oceanus 平台（本仓库） ────────────────────────────┐
   │   FastAPI ── PostgreSQL 16 + PostGIS ── Redis ── EMQX ── MinIO ── Vue3 大屏     │
   │   Agent Runtime（Run/Step/Tool/Policy/Approval/Replay/Eval）                    │
   └───┬────────────────────────────┬────────────────────────────┬─────────────────┘
       │ 【虚线】OpenAI 兼容协议     │ 【虚线】ONNX 权重           │ 【虚线】整栈容器
       │  可指向 ModelArts 在线服务  │  可经 ATC 转 om 交 CANN     │  arm64 多架构基础镜像
       ▼                            ▼                            ▼
  ModelArts 在线服务           昇腾 Atlas + CANN              鲲鹏 arm64 节点
  AGENT_MODEL_BASE_URL          ATC: onnx → om                 python:3.11-slim
  AGENT_MODEL_API_KEY           CANNExecutionProvider          PostgreSQL / Redis
  AGENT_MODEL_NAME                                             EMQX / MinIO
       ┊                            ┊                            ┊
       └─ 回落：rule_fallback       └─ 回落：CPUExecutionProvider └─ 回落：x86 现状
          （规则规划器）                  （onnxruntime CPU）           （当前编排主机）
```

---

## 四、逐行证据

### 1. ModelEngine Nexent（实线）

- **工具面**：`integrations/nexent/mcp_server/server.py` 中 21 个 `@mcp.tool()` 常驻注册；
  `WRITE_TOOLS` 元组内 11 个写入工具仅在 `SEASIGHT_MCP_ALLOW_WRITES=true` 时循环注册。
  因此"32 工具"的准确表述是 **"默认注册 21 个只读工具，开启写入开关后为 32 个"**。
- **Skills**：`integrations/nexent/skills/` 下 5 个 `SKILL.md`
  （政策证据问答、事件研判、跨文档决策、工单编排、决策轨迹审计）。
- **出站认证**：MCP 以最小权限账号登录 `/api/v1/auth/login` 取短期令牌，到期前自动刷新，
  收到 401 时重新登录并只重试一次；`SEASIGHT_API_TOKEN` 为不自动刷新的可选静态覆盖。
- **边界**：`/api/v1` 是唯一入口，MCP 不导入后端 ORM、不直连数据库。
- **已完成（2026-09-28）**：在本地 Nexent v2.6.1 上完成租户注册、21 个
  工具面加载、5 个 Skills 导入，并以 `nexent_viewer` 调用
  `knowledge_list_assets` 成功。证据见 `artifacts/nexent-platform-acceptance/`。
- **已复验（2026-09-29，登记号 R-NX-03）**：以本地官方源码部署内置
  `suadmin@nexent.com` 复验同一入口；知识域演示数据灌入后，
  `knowledge_list_assets` 返回非空资产列表（total=4），轨迹见
  `artifacts/nexent-platform-acceptance/evidence/recheck-2026-09-29-with-data.json`。
  知识进化闭环演示另登记为 R-KN-01（E1/E2），见
  `artifacts/evolution-demo/latest.json`。
- **Agent 配置证据（2026-09-29，登记号 R-NX-04）**：在本地官方源码部署中
  创建并发布 `seasight-governance-decision-agent`，绑定 5 个 Skill 与 21
  个 MCP 工具，发布版本 v2，调用关系 API 返回 21 个 MCP 工具，导出 Agent
  配置 ZIP；未配置 LLM，未跑通完整问答，非华为托管平台验收。
- **华为托管平台验收（2026-09-29，登记号 R-NX-05）**：AgentArts（区域
  cn-southwest-2，账号 `hid_b7bcgi-i88yqw0x`）已注册
  `Oceanus Domain Cognition MCP`，状态“部署成功”，工具列表加载 21 个只读
  工具；对同一公网端点执行 MCP 初始化、工具列表与 `knowledge_list_assets`
  真实只读调用，返回 total=4。界面截图见
  `artifacts/nexent-platform-acceptance/evidence/hosted-2026-09-29-mcp-tools-21.png`，
  轨迹见 `hosted-2026-09-29-tool-call.json`，结构化记录见
  `artifacts/nexent-platform-acceptance/hosted-2026-09-29.yaml`。托管平台
  Skills 导入与控制台调试调用输出仍待用户手动完成；平台侧验收不等于海域验证，
  不代表感知精度。同日创建 Agent 并配置 DeepSeek 模型（R-NX-06，2026-09-29，
  见 `artifacts/nexent-platform-acceptance/hosted-agent-2026-09-29.yaml`）；
  公网环境不支持 Skill（平台 UI 明确提示），完整 Skill 问答需私网环境 +
  私网可访问 MCP endpoint 后验收。
- **本地 MCP 端点复验（2026-09-30，登记号 R-NX-03B）**：在 `mcp 1.30.0` /
  协议 `2025-11-25` 下完成初始化、21 个只读工具加载，并真实调用
  `knowledge_list_assets`（total=4）、`dashboard_get`、`agent_runtime_status`；
  轨迹见 `artifacts/nexent-platform-acceptance/evidence/recheck-2026-09-30/`。
  本记录仅代表本地 MCP 端点复验，不是华为托管平台验收。
- **托管平台完整 Skill 问答（2026-09-30，登记号 R-NX-07）：blocked**。
  已在 AgentArts 建好私网环境 `environment-seasight-vpc-verify`（ID
  `8be4cf0c-1de3-46f9-a5cd-90224ca0a378`）与网关 `seasight-vpc-gateway`
  （ID `0fe1d7fc-776f-4292-bbc9-5b3b885d1423`），但华为云账号欠费导致
  “创建 Target”按钮 disabled，Target 数 `0/10`，启用 VPC 网络模式时
  报 `AgentArts.03002206`；完整 Skill 问答未跑通，不得写成“托管平台已验收”。
  结构化记录见 `artifacts/nexent-platform-acceptance/hosted-2026-09-30-target-blocked.yaml`。
- **托管平台完整 Skill 问答（2026-10-24，登记号 R-NX-08）：completed**。
  AgentArts VPC 私网环境内，5 Skills + 真实模型完整编排问答（WebSocket 1933 帧、
  539.7s、2254 字回答）：证据缺口时智能体**如实拒绝给出政策依据**——诚实拒答
  行为发生在托管平台内。当时 MCP 知识工具不可用（网关 Target 指向已下线旧 ECS），
  见提交包 `07_证据包/R-NX-08_COMPLETED.yaml` 与
  `artifacts/nexent-platform-acceptance/evidence/hosted-qa-2026-10-24/`。
- **平台内 MCP 真实调用（2026-10-25，登记号 R-NX-10）：completed**。
  托管智能体（App agent，API_KEY 认证）绑定 Oceanus MCP 资产（21 只读工具），
  预览调试 6 次 MCP 真实调用全通（含 `knowledge_search` 返回 200），平台调用链
  与 ECS journalctl 逐条对应；见提交包 `07_证据包/R-NX-10_COMPLETED.yaml`。
- **口径提醒（重要）**：R-NX-08（完整问答）与 R-NX-10（MCP 调用）是**两次独立
  运行**；"单次运行内 Skill 编排 + MCP 知识检索 + 引用输出"的同轨迹闭环尚未
  验收（计划登记号 R-NX-11）。答辩与材料不得表述为"托管平台内已跑通知识问答
  闭环"。

### 2. 昇腾 Atlas + CANN（虚线）

- **已就绪的事实**：推理服务不绑定具体加速卡，启动时用
  `onnxruntime.get_available_providers()` 自动探测并按 TensorRT → CUDA → CPU 顺序装配；
  随包 ONNX 与 manifest 已在 CPU ONNX Runtime 完成真实推理验收；
  模型缺失或加载失败时进入 `unavailable` 并失败关闭，不自动伪造检测框。
  这套结构使"换执行后端"是配置与运行时环境问题，而不是改代码问题。
- **未实测**：仓库中没有在昇腾硬件上装载 CANN 版 onnxruntime 并跑通的记录；
  现有运行环境为 x86 主机 CPU。
- 接入方法（ATC 转换、`CANNExecutionProvider`、Atlas 边缘盒拓扑）见
  `docs/competitions/huawei-ascend-modelarts.md`，该文每段均标注为**方案级说明、未实测**。

### 3. ModelArts 模型服务（虚线）

- **已就绪的事实**：规划器通过 `OpenAICompatibleModelClient` 调用，配置项是
  `AGENT_MODEL_BASE_URL` / `AGENT_MODEL_API_KEY` / `AGENT_MODEL_NAME`，
  与部署地址无耦合；协议为 OpenAI Chat Completions 兼容形态。
- **护栏**：模型不可用、超时、输出不合 schema 或越权时，规划器返回
  `source="rule_fallback"` 与结构化 `fallback_reason`，由确定性规则规划器接管。
  该行为有单元测试覆盖，可在现场演示"拔掉模型仍然出方案"。
- **已实测（2026-10-24，登记号 R-MA-01）**：ModelArts Studio MaaS 共享推理端点
  （`https://api.modelarts-maas.com/v1`，OpenAI 兼容形态）真实调用成功：
  GLM-5.3 / GLM-5.2 Chat Completions 推理通过；术语抽取 13/20 反超规则基线
  （R-LLM-01-maas）；证据问答双引用 + 漏油缺口拒答（R-KN-06-maas）；关系抽取
  全带类型与资产版本引用（R-LLM-02-maas）。轨迹见
  `artifacts/modelarts-maas-eval/latest.json`。
- **仍然虚线（口径收窄）**：以上仅证明"OpenAI 兼容客户端可指向 ModelArts MaaS
  并真实推理"，**不代表**昇腾裸机装载 CANN onnxruntime、ATC 模型转换或鲲鹏运行
  验证；`AGENT_MODEL_BASE_URL` 指向自管 ModelArts 在线服务部署的路径未实测。
  配置示例见 `docs/competitions/huawei-ascend-modelarts.md`。

### 4. 鲲鹏 arm64（虚线）

- **已就绪的事实**：基础镜像为 `python:3.11-slim`（官方多架构 manifest，
  arm64 可直接拉取）；依赖链为 FastAPI、SQLAlchemy、psycopg、redis、paho-mqtt 等
  python 包，以及 PostgreSQL / Redis / EMQX / MinIO 四个具备 arm64 官方镜像的组件。
  没有 x86 专有编译产物或私有二进制。
- **未实测**：当前编排在 x86 主机上验证；**没有在鲲鹏服务器上执行过 `make prod-up`**。
  因此本文只写"容器迁移说明"，不写"已在鲲鹏运行"。

### 5. openGauss（虚线，且有明确改造点）

这一行**不能"一句话带过"**，因为存在一个具体的技术阻碍：

- 初始 schema 依赖 PostGIS：`backend/db/init/01_schema.sql` 执行
  `CREATE EXTENSION IF NOT EXISTS postgis`，并定义 `location geometry(Point, 4326)` 等空间列；
  应用层用 `geoalchemy2.Geometry` 映射，查询里出现 `ST_SnapToGrid` / `ST_Transform`
  （热力图网格聚合路径）。
- **openGauss 不提供 PostGIS**。因此"换 openGauss"不等于"改连接串"，
  而是一次空间数据层替换（改为经纬度数值列 + 应用层网格化，或接入 openGauss 自身的空间能力）。
- 结构上利多的一点：模型层已具备方言回落习惯（`JSONB().with_variant(JSON, "sqlite")`），
  说明抽象层是分层设计的；但空间层当前**没有**这样的回落路径。
- 结论表述：**"openGauss 可作为主库替代方向评估；当前空间数据依赖 PostGIS，迁移需先行改造，
  未实测。"**

---

## 五、如实边界（现场被追问时的实话）

1. 只有 Nexent 一条是实线；其余三条是"架构/配置就绪、待验证"，**不是已适配**。
2. 仓库中不存在任何昇腾硬件上装载 CANN 的运行记录、鲲鹏服务器上的部署记录；
   ModelArts 侧仅存在 MaaS 共享端点调用记录（R-MA-01），不构成裸机适配验证。
3. "可接入"不等于"华为认证"或"生产 SLA"。
4. 感知侧当前为 OpenCV 传统视觉方案（零数据依赖冷启动），
   开放词汇检测通道为并行评估通道，**不改变主链路**。
5. 本文所有能力陈述均可在仓库中定位到文件；本文不包含任何未经核验的第三方数字。
