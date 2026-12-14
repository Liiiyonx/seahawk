# R-NX-11 托管平台同轨迹闭环 Runbook（blocked / not_completed）

> 目标：在华为 AgentArts 托管平台的**同一次运行**内完成
> Skill 加载与执行 → MCP 知识检索（`knowledge_search`）→ 资产/条款定位 →
> 证据不足拒答或带可核对引用的正向回答 → 证据归档与验收。
>
> R-NX-08（完整问答，当时 MCP 工具不可用）与 R-NX-10（MCP 真实调用，
> 非完整问答）是两次独立运行，**不得拼接**为 R-NX-11 的同轨迹证据。
>
> 状态（2026-11-25 复核）：**托管闭环仍为 blocked / not_completed**，
> `platform_qa_completed=false`。最新独立尝试为 2026-11-25T02:35:16Z 的 vpc2
> WebSocket 握手，网关返回 HTTP 401；该次运行登记为 `attempted`，
> identity 与 C1—C6 均未通过，不能改写为 completed。
> 证据目录：`artifacts/nexent-platform-acceptance/rnx11-runs/20261125-023452-vpc2-rnx11_20261125T023452Z_vpc2/`。
> 历史记录中没有 R-NX-11 的 `acceptance.verdict=completed` 权威记录。
> 当前没有持续运行的重试或验收监控进程；既有工单草稿没有平台回执，
> 不得声称工单已提交。
>
> HTTP 401/403 只分别证明鉴权挑战或 sandbox 层尚未就绪，不证明镜像存在，
> 也不证明权限失败的具体原因。本文所有恢复动作均为 **runbook 建议**，
> 不表示已经执行；本文不启动云资源、重试进程或监控任务。
>
> **本地能力旁证（R-NX-12，2026-11-15）**：本地 Nexent v2.6.1 的一次真实运行完成
> Skill → MCP（`as_of=2024-03-01`）→ 诚实回答，8 步/4 工具/无 run error。
> 证据位于 `artifacts/nexent-platform-acceptance/evidence/llm-qa-asof-2026-11-15/`。
> R-NX-12 只是本地 Nexent 验证，**不是 AgentArts 托管平台验收**，不能替代 R-NX-11。

## 0. 前置状态核对（历史观察，非当前实时状态）

- 2026-11-15 的历史记录显示 `<ECS_RESOURCE_ID>` 的 22/8080/443 均超时，
  控制台当时确认实例已关机。
- 共享模型端点曾返回资源过期类 403。恢复前应由授权人员确认当前 provider
  资源状态；如需切换模型链路，只登记脱敏后的 provider 与版本，不登记 API key。
- 以上观察用于制定恢复建议，不代表 2026-11-24 或之后的实时平台状态。

## 1. 基础设施恢复建议（尚未执行）

1. **开机计算实例**：控制台 → 弹性云服务器 → `<ECS_RESOURCE_ID>` → 开机。
   公网入口仅以 `<ECS_ENDPOINT>` 占位，不在文档写入具体地址。
2. **SSH 连入**：凭据位置为
   `D:/VeriCall_data/secrets/seasight_agentarts.env`。该路径只是凭据位置提示；
   不要在命令、终端记录或文档中回显用户名、密码、私钥或 token。
   ```bash
   systemctl status seasight-mcp seasight-model-relay seasight-relay-tls
   journalctl -u seasight-mcp-tunnel -n 5
   ```
   若日志输出隧道地址，仅在受控运行配置中使用，不写入公开文档。
3. **MCP 隧道**：确认 `seasight-mcp-tunnel` 服务与当前端点；端点变化时，
   在平台中把 `<MCP_ASSET_ID>` 绑定地址更新为新 URL，并发布新版本。
4. **网关 Target**：确认 `seasight-mcp-pub-gw` 的 Target 仍指向受控配置中的
   `<MCP_GATEWAY_TARGET>`，不记录私网或公网字面量地址。
5. **演示栈后端**：确认实例上 backend 容器的 18000 端口与 `/qa` 可用：
   ```bash
   curl -s http://localhost:18000/api/v1/health
   ```
   同轨迹验收使用实例侧知识库的既有公开语料；如需同步资产，应另行评估并
   保留来源与版本，不得把本地资产当作本次 MCP 返回证据。

## 2. 平台侧准备建议（AgentArts 控制台，尚未执行）

**路线优先级建议**：a1 优先，vpc2 兜底。两条路线必须分别创建独立
`run_id` 和运行目录；**不得跨路线合并帧、工具调用、日志或验收结果**。

### a1 路线

运行身份使用 `<RUNTIME_ID_A1>`、`<AGENT_ID_A1>` 与 `<MCP_ASSET_ID_A1>` 占位。
平台恢复后建议依次确认：

1. MCP 资产端点为当前可达隧道地址，旧地址不得复用。
2. 模型 provider 指向已确认可用的模型中转链路，配置中不写入 key 值。
3. 更新版本并同步部署至实例。仅创建空运行时不等于智能体已发布；实例重建
   仍依赖平台 sandbox 模板与镜像拉取恢复。

### vpc2 兜底路线

1. 确认 5 个 Skill、Oceanus MCP 资产（21 只读工具）与模型 provider 的绑定。
   资源标识统一写为 `<AGENT_ID_VPC2>`、`<MCP_ASSET_ID_VPC2>`。
2. 编辑表单不暴露 MCP 工具绑定时，不得仅凭表单推定绑定成功；应以本次运行的
   `knowledge_search` 轨迹为准。若 C2 为 0 次有效调用，按创建流程重新配置。

## 3. 同轨迹问答与取证建议（尚未执行）

1. 预览调试 → 提问：
   > 连江县海漂垃圾治理的巡查处置流程是什么？请调用知识检索工具给出依据，
   > 逐条标注引用；如果知识库中没有依据，请明确说明证据缺口。
2. 期望轨迹必须发生在**同一次 run**：Skill 加载与执行 →
   `knowledge_search` MCP 调用（成功 200，`as_of=2024-03-01`）→
   基于本次工具返回回答并输出 `[c:n]` 式可核对引用，或诚实说明证据缺口。
3. 运行前准备截图采集，运行中同步保存：
   - 平台预览调试的原始帧与事件列表，保留 run/session/chat/request/tool_call
     关联字段及时间戳；
   - 服务端 `journalctl -u seasight-mcp` 与 nginx access log 的同一时间窗日志；
   - 最终回答、工具请求/返回轨迹、脱敏配置、截图及截图 manifest。
4. 截图 manifest 必须登记本次运行所需的每张截图及其实际相对路径、采集时间和
   SHA256。未登记、文件缺失或哈希不匹配均视为缺项。
5. 验收器只在指定 run 目录内写权威记录。不得使用 R-NX-08/R-NX-10 的历史帧、
   回答或日志填补 R-NX-11 缺项，也不得在写 `completed` 后再补截图。

## 4. fail-closed 验收口径

**只有 identity 与 C1—C6 全部通过，验收器才写
`acceptance.verdict=completed`。任何失败、缺项、异常或无法判定只能登记为
`attempted` 或 `blocked`，不得写 `completed`。**

- **identity**：本次 run 的托管智能体、运行时/版本与 MCP 资产身份明确，
  且与 `run_id`、路线和运行目录一致；身份无法确认即失败。
- **completed**：identity 与 C1—C6 全部通过，C6 归档检查实际通过，
  且权威记录由验收器写入指定 run 目录。仅此时 `platform_qa_completed=true`。
- **attempted**：本次 run 已实际发起，但任一检查失败、证据缺失或结果无法判定。
- **blocked**：鉴权、sandbox、镜像、发布或依赖未就绪，导致本次 run 无法发起
  完整验收。不得把 blocked 改写为 attempted 或 completed 来凑通过率。
- 不做部分达标、跨路线达标，也不得以 C2/C4 代替 identity + C1—C6 完整验收。
- 不得表述为海域现场验证、感知精度验证或“托管平台已全面验收”。

## 4.1 identity + C1—C6 判定明细

| 检查 | 通过条件 | 失败处理 |
| --- | --- | --- |
| identity | 本次 run 的 `<RUNTIME_ID>`、`<AGENT_ID>`、`<MCP_ASSET_ID>`、版本与路线明确，并与 `run_id` 和运行目录一致 | 身份缺失、混用历史资源或跨路线关联即失败 |
| C1 Skill | **本次 run 内明确出现 Skill 加载和执行证据**，并能与本次运行轨迹关联；仅在配置中存在 Skill 或仅在提示词中提到 Skill 不够 | 缺加载/执行事件或无法关联本次 run 即失败 |
| C2 知识检索 | **本次 run 内 `knowledge_search` 成功 200，且 `as_of=2024-03-01`**；请求与返回按 `tool_call_id` 配对 | 非 200、时间口径不符、调用次数为 0 或无法配对即失败 |
| C3 回答 | **带可核对引用的正向回答，或无伪造引用的诚实拒答**；正向回答的关键引用可解析到证据，拒答必须明确证据缺口 | 引用无法核对、伪造引用、把证据不足写成确定结论即失败 |
| C4 事实回查 | **回答中的关键事实从本次 MCP 返回原样回查**；诚实拒答分支核验拒答依据来自本次返回的空结果/证据缺口，不得出现无来源关键事实 | 任何关键事实无法从本次返回回查即失败 |
| C5 精确关联 | **平台工具事件与后端同一 `run_id` 的已完成检索 RunTrace 在时间窗内精确关联**；RunTrace 须含非空步骤和链哈希。含精确 ID 的服务日志可作为补充，不能只用时间接近 | 仅时间接近、缺少关联标识、串到其他 run、Trace 缺失或状态非 completed 即失败 |
| C6 实际归档 | **原始帧、工具轨迹、回答、服务日志、精确 RunTrace、白名单脱敏配置、截图 manifest 和 SHA256 实际齐全**；manifest 登记的截图全部存在且哈希可复算匹配 | 任一文件缺失、截图未登记、manifest 缺失或 SHA256 不符即失败 |

C6 是**实际归档检查**，不接受运行后补图。截图由 manifest 登记，
每张图必须有 `captured_at`，时间落在本次 run 开始后且路径不得越界；缺项即失败，
不允许在写 `completed` 后修改归档。`config-export.json` 必须包含运行时、智能体、
版本、VPC、Skill、MCP、模型与本次 `run_id`/路线身份，且不得含非空秘密字段。
验收器逐文件重算 SHA256，并拒绝清单漏项、重复项、越界路径和篡改；权威记录
还绑定 `SHA256SUMS.txt` 自身哈希。解析失败或文件为空一律按失败处理，不得静默跳过。

## 4.2 唯一运行目录与参数

每次验收只使用一个运行目录：

```text
artifacts/nexent-platform-acceptance/rnx11-runs/<UTC>-<route>-<run_id>/
```

- `<UTC>` 为 UTC 时间戳，`<route>` 为 `a1` 或 `vpc2`，`<run_id>` 为本次唯一标识。
- 必须通过 `--out-dir` 显式指定上述目录，并通过 `--run-id` 显式指定同一
  `run_id`；不得复用历史 `run_id`。
- 验收器**不再扫描全目录最新帧**，不得从
  `artifacts/nexent-platform-acceptance/` 下挑选其他 run 的“最新”证据。
- a1 与 vpc2 各自独立验收；一条路线失败不能借用另一条路线的 C1—C6。

单次运行命令示例（建议，未执行）：

```bash
python scripts/rnx11_full_acceptance.py --once --route a1 --run-id "<RUN_ID>" --out-dir "artifacts/nexent-platform-acceptance/rnx11-runs/<UTC>-a1-<RUN_ID>/" --config-snapshot "<CURRENT_CONFIG_SNAPSHOT>.json" --screenshot-manifest "<SAME_RUN_SCREENSHOT_MANIFEST>.json"
```

需要把握手失败也留成独立 `attempted` 归档时，使用 `--once --attempt`；
它仍会执行真实握手，但不会把失败改成完成。原始帧已落盘而验收编排中断时，
可用 `--finalize-existing --out-dir "<同一RUN目录>"` 重新验收，该模式不再次调用
WebSocket，也不接受已经 `completed` 的目录。配置快照和截图 manifest 都必须来自
本次验收时间窗，不能引用历史截图或历史身份快照。

vpc2 使用独立 `<UTC>`、`<RUN_ID>` 和对应的 `<UTC>-vpc2-<RUN_ID>/` 目录。

## 4.3 自动验收的唯一通过依据

自动验收只认指定 run 目录内由验收器写入的权威记录
`acceptance.verdict=completed`，**不凭退出码**。

- 退出码 0 只表示执行器正常结束，不能证明 C1—C6 通过。
- 退出码非 0 时即使终端输出“成功”，也不能认定通过。
- 历史 YAML、旧 `COMPLETED` 命名、stdout 文本、最新帧或人工截图均不能替代
  本次权威记录。
- 没有 `acceptance.verdict=completed`，汇总结果必须保持
  `blocked` 或 `attempted`，并置 `platform_qa_completed=false`。

## 4.4 历史证据边界与已核验口径

- **R-NX-08**：历史完整问答的原始帧曾被另一次早停运行覆写；只能保留其
  integrity correction 与可核验文本，不能补造丢失帧。
- **R-NX-10**：真实 MCP 调用与非完整问答保持独立。已核验工具调用统计保持
  **6 次尝试、5 次成功**；该口径只描述调用层面，不等于 6 次完整验收，
  也不等于 5 次 R-NX-11 `completed`。
- **R-NX-08 与 R-NX-10 不拼接**：不得把前者的回答与后者的工具轨迹拼成一次
  “同轨迹闭环”。
- **R-NX-11 最新 vpc2 尝试（2026-11-25T02:35:16Z）**：独立
  `run_id=rnx11_20261125T023452Z_vpc2`，真实握手返回 HTTP 401，
  `stage=handshake`、`frame_count=0`；权威记录为
  `R-NX-11_ATTEMPTED_20261125-103758.yaml`，identity 与 C1—C6 全 false。
  同目录 6 个归档证据文件已逐文件复算 SHA256；该次 SSH 日志采集超时，
  配置快照与截图 manifest 缺失。HTTP 401 不单独证明凭据回收、欠费或镜像根因。
- **R-NX-12**：只是本地 Nexent 运行，不是 AgentArts；不得写入托管平台完成状态。
- 当前 R-NX-11 状态保持 **blocked / not_completed**。

## 5. 历史鉴权与 sandbox 观察：根因待平台确认

历史记录中曾出现 HTTP 401、身份解析错误与 runtime 的 API Key Name 为空。
这些现象只证明鉴权挑战或身份配置尚未就绪，不能证明凭据被删除、被回收，
更不能证明欠费是根因。

历史记录中还出现 HTTP 403，以及 sandbox 模板的
`NA.20000 ... no pull permission` 错误文本。403 只证明请求到达网关后的
sandbox 层未就绪；错误文本也不能单独证明镜像存在、凭据状态或权限配置的
具体根因。

以下均只能作为**待平台确认的假设**：

- workload identity 与 secret 的绑定或配置不完整；
- sandbox 镜像引用、镜像仓库授权或平台拉取链路异常；
- 欠费或资源生命周期导致凭据不可用。

没有平台回执前，不得把上述任何假设写成已证实根因，也不得声称
镜像拉取问题已定位为平台全局性问题。既有工单草稿没有回执，状态仍为未提交。

## 6. 恢复动作建议与当前运行状态

以下动作全部是 runbook 建议，**尚未由本文执行，也不声称已经执行**：

1. 由平台方确认 sandbox 模板、镜像拉取与镜像仓库授权状态，并提供可核对回执。
2. 由授权人员检查 `<WORKLOAD_IDENTITY_REDACTED>` 与
   `<KEY_NAME_REDACTED>` 的绑定；秘密值只存放在受控凭据位置，不进入文档、
   日志、截图或脱敏配置。
3. 确认 `<MCP_ASSET_ID>` 端点与模型 provider 可达，发布新版本并同步部署。
4. 分别对 a1、vpc2 执行身份与依赖探测；未就绪时保持 blocked。
5. 就绪后按第 4 节为每条路线单独发起验收，由 fail-closed 验收器判定并归档。
6. 只有在 identity + C1—C6 全部通过且 C6 实际归档检查通过后，才允许出现
   `acceptance.verdict=completed`。

**当前无持续监控、无自动重试、无平台恢复回执。**
历史轮询或 console 操作不得描述为当前仍在运行；如需重试，必须由授权人员
另行明确启动，并使用第 4.2 节的独立运行目录与参数。
