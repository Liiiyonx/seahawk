# R-NX-11 托管平台同轨迹闭环 Runbook（平台侧恢复中）

> 目标：在华为 AgentArts 托管平台的**同一次运行**内完成
> Skill 编排 → MCP 知识检索（`knowledge_search`）→ 资产/条款定位 →
> 证据不足拒答或带引用回答 → 引用输出。
> 登记 R-NX-08（完整问答，当时 MCP 工具不可用）与 R-NX-10（MCP 真实调用，
> 非完整问答）是两次独立运行；R-NX-11 补"单次运行闭环"。
>
> 状态（2026-11-15 深夜更新）：**托管侧仍在平台阻塞中**——sandbox 模板镜像
> 拉取失败（NA.20000 registry 拉取凭据欠费期间被回收，任何实例创建/重启均触发，
> console 无自助修复 API）；入站认证链已全部自证通过（401→403=网关认证过，
> 403=sandbox 层未起）。已备工单草稿
> artifacts/nexent-platform-acceptance/R-NX-11-工单草稿-NA20000镜像拉取-20261115.md；
> **恢复即自动验收脚本** scripts/rnx11_auto_acceptance.py 后台轮询中
> （WS 403→ack 第一时间自动跑同轨迹闭环并登记 yaml）。
>
> **同轨迹能力的运行时级证据已达成（R-NX-12，2026-11-15）**：本地 Nexent v2.6.1
> （赛题同框架）一次真实运行完成 Skill→MCP(as_of=2024-03-01)→诚实回答，
> 8 步/4 工具/无 run error——证据
> artifacts/nexent-platform-acceptance/evidence/llm-qa-asof-2026-11-15/。
> 对外口径：创新主线和本地全链路已完成并验收；华为托管平台的同轨迹闭环仍在
> 平台侧恢复中。

## 0. 前置状态核对（2026-11-15 实测）

- `1.95.13.110`（ECS ecs-6b91）22/8080/443 全部超时 → 实例已关机（控制台确认）。
- ModelArts MaaS 共享端点 `api.modelarts-maas.com` 返回 403 ModelArts.81112
  （资源过期）→ 中转上游"改指 MaaS"需要先重新开通 MaaS 资源；改开前继续用
  DeepSeek 中转链（与 R-NX-08 同链路，口径已登记）。

## 1. 基础设施恢复（华为云控制台，约 15 分钟）

1. **开机 ECS ecs-6b91**：控制台 → 弹性云服务器 → ecs-6b91 → 开机（按需 ¥0.08/h，
   用完可再关机）。确认公网 IP 仍为 1.95.13.110。
2. **SSH 连入**（本机用 paramiko 密码登录，凭据见
   `D:/VeriCall_data/secrets/seasight_agentarts.env`；原生 ssh key 会被拒）：
   ```bash
   systemctl status seasight-mcp seasight-model-relay seasight-relay-tls
   journalctl -u seasight-mcp-tunnel -n 5   # 快速隧道当前 URL
   ```
3. **MCP 隧道**：`seasight-mcp-tunnel` 服务若存活，trycloudflare URL 不变
   （R-NX-10 yaml `endpoint_stability_supplement`）；若服务死掉/URL 变化，
   按该节流程恢复并把**平台 MCP 资产端点更新为新 URL**（App agent 绑定的
   Oceanus MCP 资产 91c76b1e）。
4. **网关 Target**：确认 `seasight-mcp-pub-gw` 的 Target 仍指向
   `https://192.168.0.230:8080/mcp`（ECS nginx TLS 双路径）；ECS 关机期间
   Target 不会丢，开机即恢复。
5. **演示栈后端**：ECS 上 backend 容器 18000（含知识资产与 /qa）应随 docker
   服务自启；`curl -s http://127.0.0.1:18000/api/v1/health` 验证。
   注意：本地新增的条款/多模态资产（R-KN-10/11）在**本机演示库**，ECS 库没有；
   同轨迹闭环演示用 ECS 库的现有 20 份公开语料即可，或从本机导出资产后
   经 API 灌入 ECS（脚本 `scripts/register_standard_clauses.py --register`
   把 `QA_BASE` 指到 ECS 隧道地址可复用）。

## 2. 平台侧准备（AgentArts 控制台）——双路由，a1 优先

**路线优先级（2026-11-16 定）**：a1 路线优先（MCP 已绑定有 R-NX-10 六次调用实据），
vpc2 兜底（MCP 绑定未知）。全链编排器（rnx11_full_acceptance.py）会自动按
a1 → vpc2 顺序各跑一次，任一路 C2+C4 过即达标。

**a1 路线**（agent-arts-rnx10-seasight-a1 / 2942d994，绑定 vpc3 agent 2e8b6756），
恢复后需三个控制台动作：

1. MCP 资产 91c76b1e 端点更新为 ECS 隧道新 URL（旧 trycloudflare URL 已死；
   快照内烤死的 URL 是 105004 报错根因）；
2. 模型 provider 切到 DeepSeek 中转（Base_url=https://192.168.0.230:8080/v1，
   R-NX-08 同链路；原 GLM-5.3 MaaS 已过期 81112）；
3. 「更新版本 + 同步部署至实例」（平台机制：deploy 只建空运行时，必须 UI 发布
   版本才注入智能体；实例重建依赖平台镜像拉取恢复）。

**vpc2 兜底路线**（seasight-governance-agent-vpc2 / 8d0e4717）：

1. 确认绑定：5 个 Skill + Oceanus MCP 资产（21 只读工具）+ DeepSeek provider
   （Base_url=https://192.168.0.230:8080/v1）。
2. **绑定风险预登记**：编辑表单不暴露 MCP 工具绑定（§13.11）；若运行后 C2=0 次
   MCP 调用，按创建流程重建并绑定网关工具面。

## 3. 同轨迹问答（一次运行内完成全部环节）

1. 预览调试 → 提问（要求走知识工具并给引用）：
   > 连江县海漂垃圾治理的巡查处置流程是什么？请调用知识检索工具给出依据，
   > 逐条标注引用；如果知识库中没有依据，请明确说明证据缺口。
2. 期望轨迹（同一次 run）：Skill 编排 → `knowledge_search` MCP 调用
   （返回资产版本/片段）→ 基于工具结果回答并输出 [c:n] 式引用或诚实拒答。
3. 证据采集：
   - 平台侧：预览调试的事件列表（含 MCP 工具调用入参/出参、时间戳）导出/截图；
   - 服务端：`journalctl -u seasight-mcp`（或 nginx access log）同一时间窗逐条
     对应（R-NX-10 口径）；
   - 引用审计：若时间允许，把答案贴入本地 /qa 复现同一问题的
     `citation_audit`（R-KN-09），作为"引用可校验"的旁证。
4. 登记：`R-NX-11_COMPLETED.yaml`（supersedes 关系注明补齐 08+10 的拼接缺口），
   12 截图 + 2 服务端日志按 R-NX-10 惯例放 `evidence/hosted-qa-<date>/`。

## 4. 验收口径

- 通过 = 同一次运行内：Skill 编排 + ≥1 次 `knowledge_search` 真实调用（200）
  + 回答基于工具返回内容 + 引用或诚实拒答，且平台事件与服务端日志时间戳对应。
- 不得表述为：海域现场验证、感知精度、或"托管平台已全面验收"。

## 4.1 六条验收标准 → 自动流水线映射（2026-11-15 深夜落地）

恢复信号出现后，`scripts/rnx11_full_acceptance.py --loop` 自动执行，逐条判定：

| 标准 | 采集器 | 自动化程度 |
| --- | --- | --- |
| C1 Skill 编排事件 | 帧分析：read_skill_md 调用或 skill 事件类型（hosted-ws-run-frames.json） | 全自动 |
| C2 ≥1 次 knowledge_search 200 | 帧分析：chat.tool_call/tool_result 按 tool_call_id 配对 + success 判定 | 全自动 |
| C3 [c:n] 或明确拒答 | 帧重建回答（delta str/dict 双形态兜底）+ 正则/拒答标记 | 全自动 |
| C4 回答来自 MCP 返回 | knowledge_search 结果特征片段（≥14 字符）回查答案 | 全自动 |
| C5 时间戳对应 | paramiko SSH 拉 journalctl -u seasight-mcp（--utc）+ nginx access.log，与帧时间窗比对 | 全自动（ECS 开机后） |
| C6 证据归档+截图 | R-NX-11_COMPLETED/ATTEMPTED yaml 自动登记 + 帧/日志落盘；控制台截图按 R-NX-10 惯例人工补拍 | 半自动 |

**恢复后仍需人工的步骤（约 10 分钟）**：①开机 ECS ecs-6b91（1 分钟，脚本检测不可达时会打印此步骤）；②确认 vpc2 绑定（5 Skill + Oceanus MCP 资产 91c76b1e + DeepSeek provider），若 MCP 资产端点有变需"编辑保存新版本+同步部署至实例"；③控制台预览调试补截图 ×4-6 张。其余（探测/运行/帧分析/日志比对/登记）全自动。

**已知风险预登记**：若 C2/C4 失败 → 最大可能是 vpc2 未绑定 MCP 资产（编辑表单不暴露绑定，需按创建流程重建）；若 C5 失败 → 核对 nginx/mcp 服务与时间窗时区。任一标准不过 → 登记 R-NX-11_ATTEMPTED.yaml（如实，含下一步动作），绝不写 completed。

## 4.2 历史证据完整性更正（2026-11-15）

R-NX-08 COMPLETED 引用的 2254 字回答原始帧，已被同日晚间另一次早停运行覆写丢失
（当时证据目录按日期命名、无运行序号）。已：①R-NX-08 yaml 加 integrity_correction
注记（复核口径=yaml 文本 + R-NX-10 的 MCP 调用证据）；②rnx08 运行器改为带运行
序号+verdict 的独立目录，杜绝覆写。

## 5. 2026-11-15 欠费恢复与凭据重建实录(自动化完成)

**根因链(实锤)**:欠费冻结期间 CSMS secret `workloadidentity-a890309b`
(vpc2 workload identity `agent-managed-seasight-governance-agent-vpc2` 的
API key 存储)被平台删除 → 身份解析报 `AgentIdentity.1005 CSMS secret not found`
→ runtime 详情 `API Key Name: --` → 一切 WS 调用 401。

**修复路径(全部经 console API,cftk 头)**:
1. console 变更 API 的 CSRF 头是 **`cftk`**(cookie `cftk`/`console_cftk`)——
   此前 7 种 X-CSRFTOKEN 组合全败的根因;GET/PUT/DELETE 均需携带。
2. CSMS 重建 secret:`POST /dew/v1/{project}/secrets`(console 代理,无包装 body,
   字段 `name`+`secret_string`,secret_type COMMON)→ id ac0dc724,ENABLED。
3. 身份重绑:`PUT /agent-identity/rest/v1/workload-identities/{name}` body 带
   `authorizer_configuration.key_auth.api_keys=[{api_key_name,api_key}]`
   → 服务端以正确格式写 CSMS → `GET .../authorizer-configuration` 200 返回 key 明文
   (write-only 字段在 `GET /core/agents/{id}` 中恒空,勿以读回为判断依据)。
4. runtime 重建:旧实例 sandbox 模板卡 Error,`DELETE /agentarts/v1/core/runtimes/{id}`
   (204)后 `POST /agentarts/v1/core/runtimes` 全量 body 重建
   (快照:artifacts/demo-video-track3/vpc2_runtime_snapshot.json)。
   **identity_configuration 必须带完整 `{api_key_name,api_key}` 值**,
   只给名字或缺字段 → 网关 401;完整 → 认证通过(403=sandbox 层)。

**结果**:网关入站认证已通过(401→403);Bearer key
`zwcdl****(明文仅存 D:/VeriCall_data/secrets/seasight_agentarts.env,不入仓库/文档)`。

**剩余阻塞(平台侧)**:sandbox 模板创建实例时拉官方镜像
`agentarts-claw/claw-agent:1.0.0_20260923153` 报
`NA.20000 image registry auth check failed: no pull permission in registry access`,
模板状态 Error;本机 `docker pull` 同样被拒(SWR 私有镜像,需登录)。
→ 平台 registry 拉取凭据欠费期间被回收,console 无修复 API。
处理:后台每 5 分钟自动重试 WS(scripts/rnx11_ws_retry_loop.py),
同时建议提 AgentArts 工单。凭据链与认证链的重建本身已构成 R-NX-11 的
"托管平台同链路恢复"过程证据。

## 6. 2026-11-15 补充:a1 双通道探测与平台全局确认

- a1 runtime(agent-arts-rnx10-seasight-a1,2942d994,绑定 vpc3 agent 2e8b6756)
  身份 key 已同步重建(secret workloadidentity-715fd96d,APIKey-seasight-rnx10,
  新 key 存 secrets `SEASIGHT_AGENTARTS_API_KEY_A1_RNX11`)。
- 热实例存活期间(未重启):`POST /runtimes/{a1}/sessions-start` **HTTP 200**
  (Bearer 新 key 鉴权通过,"Session generated successfully");
  `WS /ws` → 500(node-proxy 平台通道差异,与 R-NX-10 记录一致)。
- `/invocations` SSE 通道 **200 流式响应正常**,但 a1 版本快照内烤的自定义 MCP URL
  已死(105004 mcp's url is illegal)→ v3 部署重启后实例重建触发
  **同一 NA.20000 镜像拉取失败** → a1 sandbox 模板也进入 Error。
- **结论确证:镜像拉取失败是平台全局性问题**(任何 sandbox 创建/重启均触发),
  非单一 runtime 配置问题;console 全部 API(core/na/sandbox)均无 sandbox
  模板管理端点。恢复信号 = WS 403 转为 ack/200
  (后台 scripts/rnx11_ws_retry_loop.py 每 5 分钟自动检测)。
