# 设备接口权威定义（MQTT 帧格式 / ACK 账本 / 超时时序）

> 本页是**端到端接口的单一权威落点**。主题命名的动机与总表见 [mqtt-topics.md](mqtt-topics.md)，
> 本页聚焦三件被追问最多的事：帧里有什么、ACK 怎么记账、超时怎么重派。
> 代码权威顺序：**实现 > 本页 > 其他文档**；发现不一致以 `backend/app/mqtt/` 实现为准并回改本页。

## 1. 信封字段（Envelope，全部上行/下行消息统一）

入站解析**冻结信封字段优先**（实现：`backend/app/mqtt/ack.py`）：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `ack_id` | string | 回执唯一 ID（一回执一条） |
| `command_id` | string | 对应命令 ID；约定 `cmd_{task_id}` 可反推 |
| `device_id` | string | 设备标识（与主题 `marine/{site}/{device}` 中一致，不一致整条拒绝） |
| `seq` | int | 设备侧单调递增序号（重复回执判别依据） |
| `ts` | string | 设备侧时间戳（ISO 8601） |

**冲突处理**：信封冻结字段与主题路径/反推值**同时存在但不一致 → 整条拒绝**（不猜测、不取并集）。

## 2. 主题与帧速查

| 主题 | 方向 | QoS | 保留 | 载荷要点 |
| --- | --- | --- | --- | --- |
| `marine/{site}/{device}/event` | 上行 | 1 | 否 | 事件（检测结果/坐标/类别/图片引用） |
| `marine/{site}/{device}/telemetry` | 上行 | 0 | 否 | 心跳/电量/仓容（高频，丢帧无害） |
| `marine/{site}/{device}/status` | 上行 | 1 | 是 | 设备状态（离线遗嘱 LWT 亦落此主题） |
| `marine/{site}/{device}/cmd` | 下行 | 1 | 否 | 控制命令（派单/返航/急停） |
| `marine/{site}/{device}/cmd_ack` | 上行 | 1 | 否 | 命令回执（入 ACK 账本） |
| `robot/{robot}/task` | 下行 | 1 | 否 | 工单下发 |
| `robot/{robot}/progress` | 上行 | 1 | 否 | 工单进度 |
| `robot/{robot}/ack` | 上行 | 1 | 否 | 工单回执（入 ACK 账本） |

订阅端只用 `Topics` 类的通配符（`marine/+/+/telemetry` 等），**禁止 `#` 大范围订阅**（`topics.py` L19-31）。

## 3. ACK 审计账本（t_task_ack）

> 语义："一 `command_id` 一条规范回执 + 重复统计"（`01_schema.sql` L512-536）。

- `command_id` **UNIQUE**：首条回执固化为规范回执，**重复到达只累计计数、不覆盖首次**；
- 账本字段：`command_id / ack_id / device_id / seq / 状态 / 到达时刻 / 重复计数`；
- 用途：审计回放（"这条命令到底执行没执行"）唯一可信来源——**回放只读账本，不读内存态**。

## 4. 超时与重派时序

```
派单(cmd/task, QoS1) ──► 等 cmd_ack/ack
   │  30s 无回执 → 状态=超时，工单保留原状态
   │              → 超时重派（新 command_id，同一 task_id）
   │              → 重派仍超时 → 转人工处置工单
   ▼
回执到达 → 账本记账（首条固化） → 状态迁移 → WS 推送前端
```

- **重派不改 task_id、换 command_id**：审计链上能看到"同一工单的第 N 次尝试"；
- 仿真链路（`backend/app/services/sim.py`）生成的设备报文**直接进正式 MQTT handlers**——
  状态迁移、ACK、轨迹、WS 推送与真机同一条生产链路，评测即所见。

## 5. 变更纪律

改帧格式/字段语义：先改实现 → 回改本页 → 提交信息里带"接口变更"字样。
历史帧的兼容策略只增不删（字段可废弃、不可复用旧名新义）。
