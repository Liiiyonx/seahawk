# 养殖区现场试点与影子决策方案（预注册草案 · 尚未开展）

登记号：R-FP-01
状态：**方案已就绪，现场观测与影子决策尚未开展**。本文档不得被引用为"已完成现场验证"。
关联：`backend/app/services/evidence_gate.py`、`scripts/run_shadow_decisions.py`、
`artifacts/field-pilot/`。

## 0. 先说清楚系统现状（避免方案建立在不存在的能力上）

代码核查结果，方案必须按这些事实设计：

| 事项 | 现状 | 证据 |
| --- | --- | --- |
| 垃圾类别 | **4 类**：`foam` / `plastic` / `fishing_gear` / `other`；高优先级为 `foam`、`fishing_gear` | `backend/app/models/event.py:25-42` |
| 养殖区实体 | **不存在**。只有 `township`（乡镇）字段，无区域表、无中心坐标、无半径 | `backend/db/init/01_schema.sql:71-104` |
| 影子模式 | **不存在**。所有派单都会真实下发 MQTT 指令 | `backend/app/services/dispatch.py:118-176` |
| 观测入口 | `marine/{site}/{dev}/event`，QoS1，`(device_id, seq)` 幂等 | `backend/app/mqtt/topics.py:45-47`、`backend/app/services/event.py:34-116` |
| 到场复核 | `t_task.review_result` ∈ `confirmed`/`not_found`/`recheck`/`pending`，是误报率的现成数据源 | `backend/app/models/task.py:103-109` |
| 轨迹 | `t_track` 按日分区，含位置/电量/三仓占用/速度/舵机遥测 | `backend/db/init/01_schema.sql:153-188` |
| 清理量 | `t_task.collected_weight`（kg，作业后补录） | `backend/app/models/task.py:152` |

**因此本试点的第一项工作是补数据，不是补算法**：养殖区边界必须实测，
授权依据必须实际取得，影子决策必须离线运行。

另需如实声明：评测基准 `backend/tests/evidence_gate_eval/scenarios.py` 使用的
5 个类别名（`eps_buoy_fragment` 等）是**合成情景标签**，与生产 4 类不同名。
二者交叉映射见 §3.2，论文中不得混用。

## 1. 研究问题

- **Q1（观测充分性）**：在真实养殖区，固定断面重复观测能否把"执行时刻目标是否
  仍在作业区内"的不确定性压到门控可放行的水平？需要多长的观测龄期上限？
- **Q2（授权证据缺口）**：把真实事件喂给执行时门控，**有多少比例因缺少合法
  授权依据而被暂缓**？这是当前合规链路的实测缺口，不是算法缺陷。
- **Q3（影子决策一致性）**：门控的影子判定与现场人工实际决策的一致率、
  分歧案例的归因分布如何？
- **Q4（漂移模型适用性）**：场景化漂移模型的方向/量级与实测漂流是否一致？
  **这是模型校验，不是预报精度声明。**

明确**不**研究：清理效率提升、生态收益、垃圾总量减少。这些需要对照组与
更长时间尺度，本试点不具备条件（见 §8）。

## 2. 场地与断面

### 2.1 选点

连江养殖区（系统 seed 数据已含马鼻镇、黄岐镇等乡镇）。选 **2 个养殖片区**，
每片区满足：

- 有可核实的养殖租赁边界（海域使用权证或养殖证附图）；
- 有既有岸基摄像头点位（`device_type='shore_camera'`）或可架设点位；
- 有可配合的作业船与现场负责人；
- 避开 nature_reserve / protected_fishery 类敏感区——本试点只做 `collect_debris`
  与 `survey_only`，**不做任何倾倒、焚烧或生态损害性活动**。

### 2.2 固定断面

每片区布 **3 条固定断面**，共 6 条。断面用 GPS 打点固定，写入
`artifacts/field-pilot/transects.json`：

```json
{"transect_id":"TR-MB-01","township":"马鼻镇","zone_id":"LEASE-MB-A",
 "start":{"lat":26.xxxxx,"lng":119.xxxxx},"end":{"lat":26.xxxxx,"lng":119.xxxxx},
 "length_m":800,"bearing_deg":45,"surveyed_at":"...","survey_method":"RTK-GPS",
 "lease_boundary_source":"海域使用权证附图编号"}
```

断面长度 500–1000 m，方位覆盖涨落潮主流向。每条断面两端与中点各设 1 个
**固定观测站**（共 18 站），站位坐标一次性测定，后续重复观测必须回到同一站位
（容差 ≤ 10 m，用 GPS 记录实际偏差）。

### 2.3 养殖区边界实测

**这是补 §0 缺口的前置工作。** 用 RTK-GPS 沿租赁边界走一圈，导出多边形；
若边界为规则浮球阵列，可用角点拟合圆/矩形，记录拟合残差。产出：

```json
{"zone_id":"LEASE-MB-A","kind":"aquaculture_lease","jurisdiction":"CN-FJ-LJ",
 "center_lat":26.xxxxx,"center_lon":119.xxxxx,"radius_m":1200,
 "polygon":[[lat,lng],...],"boundary_residual_m":18.5,
 "source":"海域使用权证 + RTK 实测","surveyed_at":"..."}
```

`radius_m` 取**内切圆半径**（保守），不用外接圆——门控的 `prob_inside` 以圆
近似多边形，取内切圆才不会把区外点判成区内。多边形与圆的面积差必须记录，
论文中如实说明圆近似的保守性。

## 3. 观测方案

### 3.1 重复观测日

每片区 **6 个观测日**，共 12 个片区·日。每日：

- 3 个时段：早（06:00–08:00）、中（11:00–13:00）、晚（16:00–18:00），
  覆盖不同光照与潮位；
- 每时段沿 3 条断面各走 1 趟，每站停留观测 **≥ 3 分钟**；
- 每站记录：GPS 实际站位、时间戳、海况、照片/视频（存 MinIO，受控相对 `evidence_key` 回填）。

**重复观测同一漂浮物**是 Q1 的关键：对可见漂浮物按 §3.3 编号，在后续时段
复观，得到真实的位置时间序列——这是校验漂移模型的唯一实测依据。

### 3.2 类别记录（双层）

生产枚举只有 4 类，不足以描述养殖区垃圾形态。采用**双层记录**：

- `main_class`：严格取生产 4 类之一（入库用，保证与系统一致）；
- `subtype`：自由文本细类（分析用），养殖区专用清单：

| main_class | 养殖区细类（subtype） |
| --- | --- |
| `foam` | EPS 浮球整球、EPS 浮球碎块、泡沫浮筏板、保温箱碎片 |
| `plastic` | 塑胶浮球、塑料瓶、塑料袋、塑料桶、浮筒 |
| `fishing_gear` | 废旧渔网、绳索、饵料包装袋、养殖笼具、浮绠 |
| `other` | 木板、生活杂物、藻类聚集、死鱼、木桩 |

与评测合成标签的交叉映射（论文附录用，**不得反向混用**）：

| 评测合成标签 | 生产 main_class | subtype |
| --- | --- | --- |
| `eps_buoy_fragment` | `foam` | EPS 浮球碎块 |
| `foam_float` | `foam` | EPS 浮球整球 |
| `derelict_fishing_gear` | `fishing_gear` | 废旧渔网 |
| `feed_bag` | `fishing_gear` | 饵料包装袋 |
| `plastic_drum` | `plastic` | 塑料桶 |

### 3.3 漂浮物编号与复观

对每个可辨识漂浮物给 `FP-{片区}-{序号}` 编号，拍照存档。复观时记录
`同一编号 / 疑似同一 / 新目标`三态，**不得把"疑似"当"同一"**用于漂移拟合。
编号台账进 `artifacts/field-pilot/debris_ledger.jsonl`。

### 3.4 海况与协变量（每站每时段必录）

| 字段 | 单位/取值 | 用途 |
| --- | --- | --- |
| `sea_state` | 0–6 级（蒲福风级对应海况） | 分层分析；≥4 级停止小艇作业 |
| `wind_speed_mps` / `wind_dir_deg` | m/s / 度 | 漂移模型输入对照 |
| `current_speed_mps` / `current_dir_deg` | m/s / 度 | 漂流浮标实测（§3.5） |
| `tide_stage` | 涨/落/平潮 + 潮高 m | 养殖区流向反转的关键 |
| `visibility_m` | m | 观测可靠性 |
| `wave_height_m` | m | 检测置信度协变量 |
| `water_temp_c` | ℃ | 记录用 |
| `observer_id` | 匿名编号 | 评分者效应 |

**缺测必须记 `null`，禁止填 0 或估算值冒充。** 这与系统既有约定一致
（`t_report_daily.coverage_area` 用 NULL 表示未统计，见 `01_schema.sql:203-206`）。

### 3.5 漂流浮标（漂移模型校验）

每个观测日投放 **3 枚 GPS 漂流浮标**（带编号，回收），采样间隔 ≤ 60 s，
漂流时长 ≥ 2 h。浮标应覆盖不同风阻面积（模拟 EPS 浮球 vs 渔网）。
产出 `artifacts/field-pilot/drifters.jsonl`：轨迹点 + 投放/回收时刻 + 风阻类型。

用途：把实测轨迹与 `debris_drift.propagate` 的场景化预测对比，报告
**方向偏差（度）与位置偏差（m）随时长的分布**。

**边界**：`debris_drift.py` 是理想化近岸场景模型（恒定流 0.15 m/s @45°、
风阻 0.02/0.04、偏转 15°、水平扩散 0.5/2.0 m²/s），**不含真实流场、不含
 Stokes 漂流、不含搁浅/上岸、不含潮周期反转**。因此本项只能得出
"场景模型在何种海况下量级可用"，**不能**得出"漂移预报精度达 X"。
养殖区潮流反转明显，预期模型在涨落潮转换时段偏差最大——这须如实报告。

## 4. 影子决策（只记录，不执行）

### 4.1 为什么必须离线

生产派单链路 `finalize_dispatch` 会真实下发 MQTT 指令
（`backend/app/services/dispatch.py:118-176`），且**没有影子开关**。
在活链路上加开关会改动派单收尾这一已被 AST 守卫测试保护的关键路径，
风险与本试点收益不匹配。

因此影子决策**完全离线**：`scripts/run_shadow_decisions.py` 读取导出的真实
事件与试点采集的授权/审批记录，调用 `evidence_gate.evaluate`，把判定与证书
写入 JSONL。**不连接 MQTT，不写 t_task，不下发任何指令。**

### 4.2 输入

`artifacts/field-pilot/shadow_input.jsonl`，每行一个决策请求：

```json
{"event_id":"evt_CAM-MABI-01_000123","zone_id":"LEASE-MB-A",
 "observed_at":"2026-..T06:12:00+08:00","lat":26.xxxxx,"lng":119.xxxxx,
 "sigma_m":35.0,"main_class":"foam","subtype":"EPS 浮球碎块","confidence":0.91,
 "planned_execution_time":"2026-..T07:00:00+08:00",
 "action_type":"collect_debris","method":"surface_skim",
 "vessel_id":"RV-xx","operating_subject":"...","target_lat":26.xxxxx,"target_lon":119.xxxxx,
 "clauses":[...],"mandate":{...}|null,"permit":null,"approval":{...}|null,
 "human_actual_decision":"dispatch|hold|deny|re_observe|re_approve",
 "human_recorded_before_gate":true,
 "human_decided_at":"...","human_reason":"自由文本",
 "review_result":"confirmed|not_found|recheck|pending|null"}
```

`sigma_m` 由 §4.3 标定得到，**不得随手填**。`human_actual_decision` 由现场负责人独立记录，**在看到门控判定之前**填写，并置 `human_recorded_before_gate: true`；未确认盲态的记录不进入人机一致率分析，防锚定。

### 4.3 定位不确定性标定（sigma_m 的来源）

门控的位置概率完全依赖 `sigma_m`，它必须是实测量：

- 在已知坐标的固定靶标（浮球阵列角点，RTK 测定）上，用同一摄像头/同一模型
  重复检测 **≥ 30 次**，覆盖不同时段与海况；
- 计算检测坐标相对真值的误差分布，取 **径向误差的 68% 分位数**作为 `sigma_m`
  的基准值（对应 1σ 圆概率）；
- 按 `main_class` 与 `sea_state` 分层报告；样本不足的层如实标注
  `sigma_source="insufficient_calibration"` 并在分析中单列，不并入主结果。

产出 `artifacts/field-pilot/sigma_calibration.json`，至少包含 `layers`（键为 `main_class|sea_state`）及各层 `n`、`sigma_m`。**这是把合成基准接到真实数据的唯一桥梁**。输入行即使自带 `sigma_m`，若没有标定文件或对应层样本不足，仍标记 `insufficient_calibration` 并排除主分析；临时回退值只用于单行诊断，不得冒充实测。

### 4.4 授权与审批记录采集

试点期间实际收集：

- 作业授权（`mandate`）：谁授予、授予谁、覆盖哪个 zone、允许哪些 action_type、
  有效期。**若取得不到，就记 `null`**——这正是要测量的缺口。
- 条款引用（`clauses`）：从 `artifacts/standard-clauses/` 已登记资产中选取，
  逐字哈希必须与登记一致；映射 `review_status` 仍为 `pending_domain_review`。
- 审批（`approval`）：现场负责人签字记录，含 `bound_plan_hash`、
  `bound_evidence_hash`、`valid_until`、`decided_by`、`authority_scope`。

**重要预期**：已登记条款中**没有任何一条授予清理作业权**
（`backend/tests/test_evidence_gate.py::test_no_registered_clause_grants_cleanup_authorization`
断言授予清单为空）。因此在取得真实作业授权之前，影子决策**大概率以
`authorization_basis_missing` 暂缓**。这是 Q2 要测的量，不是脚本故障，
不得为了让结果好看而伪造授权记录。

### 4.5 输出

`artifacts/field-pilot/shadow_decisions.jsonl`，每行含：
`event_id`、`zone_id`、`evaluated_at`、`decision`、`evidence_gaps`（码+详情）、
`hard_violations`、`p_valid`、`p_valid_after_approval_delay`、`margin_m`、
`sigma_m`、`sigma_source`、完整证书、`human_actual_decision`、
`agree`（布尔）、`disagreement_kind`。

汇总 `shadow_summary.json`：判定分布、缺口码频次、人机一致率、
分歧归因（门控更保守 / 人工更保守 / 依据不同）、按海况与类别分层。

### 4.6 安全约束

- 影子脚本**只读**输入文件，**只写** `artifacts/field-pilot/`。
- 不导入 `app.mqtt.client`，不导入 `app.services.dispatch`。
- 现场任何真实作业仍走既有人工流程与既有审批，门控判定**仅供参考**。
- 海况 ≥ 4 级、能见度 < 500 m、或夜间无照明时**停止小艇观测**，改为岸基观测。

## 5. 样本量与功效（事前声明）

| 量 | 目标 | 依据 |
| --- | --- | --- |
| 片区 | 2 | 覆盖不同流向与养殖密度；不足以做片区级推断 |
| 断面 | 6（每片区 3） | 固定断面是重复观测的前提 |
| 观测日 | 12（每片区 6） | 覆盖大小潮各 ≥ 2 日 |
| 站·时段观测 | 12 × 3 时段 × 3 断面 × 3 站 = **324** | 每次 ≥ 3 min |
| 编号漂浮物 | ≥ 60，其中 ≥ 30 有 ≥ 2 次复观 | 漂移校验需 ≥ 30 条轨迹对 |
| 漂流浮标轨迹 | 12 日 × 3 枚 = **36** | 每枚 ≥ 2 h、≤ 60 s 采样 |
| sigma 标定检测 | ≥ 30 次/层，≥ 4 层 | 68% 分位数的稳定估计 |
| 影子决策请求 | ≥ 200（来自真实 `t_event` 导出） | 缺口率估计 |

**功效声明（诚实版）**：

- Q2 的缺口率：n=200 时，若真实缺口率 ≈ 0.9，95% CI 半宽约 ±0.04
  （`1.96·sqrt(0.9·0.1/200)`）。**但事件按设备与日期聚类**，有效样本远小于
  200；须按 `device_id × 观测日` 聚类做 bootstrap，CI 会明显更宽。
- Q3 的一致率：同样按聚类报告，**不得把 200 次判定当 200 个独立样本**。
- Q4 的漂移偏差：36 条轨迹、每条 ≥ 2 h，只能给**量级与方向性**结论，
  不足以拟合新的漂移模型参数。若要做参数拟合，需另行设计采集量。
- Q1 的观测龄期上限：来自复观对的时长分布，是**描述性**结论，
  不是"保证 X 分钟内放行安全"的承诺。

**这是事前估算，不是已达成样本。** 任何一项未达标必须如实报告实际 n 并降级结论。

## 6. 分析计划

1. **缺口率**（Q2）：`P(decision ∈ {hold, deny})` 与缺口码频次表，按
   `device_id × 观测日` 聚类 bootstrap（2000 次，种子固定）给 95% CI。
   汇总字段名为 `hold_or_deny_rate`，不得解释为仅 `hold` 的比例。
2. **人机一致性**（Q3）：Cohen's κ（门控 vs 人工，5 类判定）；分歧案例
   逐条归因并列表，**不做事后合理化**。κ 的 CI 同样按聚类 bootstrap。
3. **漂移校验**（Q4）：对每条复观对/浮标轨迹，计算预测与实测的
   方向偏差（度）、位置偏差（m）随时长曲线；按 `sea_state` 与 `tide_stage`
   分层；报告涨落潮转换时段的偏差是否显著更大。
4. **不确定性标定**（§4.3）：径向误差分布、68%/95% 分位数、按类别与海况分层；
   报告层内样本量，不足者单列。
5. **观测龄期**（Q1）：复观对的 `p_valid` 随龄期衰减曲线，与合成基准的
   衰减曲线并列，**只比较形状与量级，不声称数值等价**。

多重比较：Q4 的分层检验按 Holm 校正。所有分析脚本与种子随材料归档。

## 7. 数据管理与复现

```
artifacts/field-pilot/
  transects.json            断面与站位（RTK 实测）
  zones.json                养殖区边界（多边形 + 内切圆 + 拟合残差）
  observations.jsonl        站·时段观测（含海况协变量，缺测为 null）
  debris_ledger.jsonl       漂浮物编号台账与复观三态
  drifters.jsonl            漂流浮标轨迹
  sigma_calibration.json    定位不确定性标定
  shadow_input.jsonl        影子决策请求（含人工独立判定）
  shadow_decisions.jsonl    门控判定 + 证书
  shadow_summary.json       汇总与聚类 CI
  pilot_manifest.json       种子、SHA256、实际 n、未达标项、结论边界
```

复现（影子决策部分）：

```
PYTHONIOENCODING=utf-8 PYTHONPATH=backend .venv/Scripts/python.exe scripts/run_shadow_decisions.py \
    --input artifacts/field-pilot/shadow_input.jsonl \
    --zones artifacts/field-pilot/zones.json \
    --sigma-calibration artifacts/field-pilot/sigma_calibration.json \
    --out artifacts/field-pilot
```

该脚本只产出 `shadow_decisions.jsonl` 与 `shadow_summary.json`（含按
`device_id × 观测日` 聚类的 bootstrap CI、缺口码频次、人机一致率与逐条分歧）。
`pilot_manifest.json` 由试点负责人汇总全部材料后手工归档，不由该脚本生成。

脚本启动与结束时断言本进程未导入 `app.mqtt.*` 与 `app.services.dispatch`，
从机制上保证"只记录、不下发"。

个人数据：观测者与被试用匿名编号；船舶 AIS 与养殖户信息不进入公开归档；
照片中出现的人脸与船名在归档前打码。按所在机构要求确认伦理与数据出境合规。

## 8. 结论层级边界

本试点**若完成**，可支持：
- "在实测养殖区中，执行时门控对真实事件的授权证据缺口率为 X（聚类 CI）"；
- "门控影子判定与现场人工判定的一致率为 κ，分歧主要归因于 …"；
- "场景化漂移模型在 Y 海况下的方向/位置偏差量级为 Z，涨落潮转换时段偏差更大"；
- "该摄像头/模型在该区的定位不确定性 1σ 约为 S 米（分层）"。

本试点**不能**支持：
- **清理效率提升或垃圾总量减少**——无对照组、无随机化、时间尺度不足；
- **生态收益或养殖产量影响**——未测量任何生态或生产终点；
- **法律正确性**——条款映射仍 `pending_domain_review`，作业授权须主管机关认定；
- **漂移预报精度**——模型为理想化场景，不含真实流场/潮周期/搁浅；
- **普遍安全性**——2 个片区、便利样本，不外推到其他海域；
- **门控可替代人工审批**——影子决策仅供参考，真实作业仍走既有审批。

若试点未开展或样本未达标，论文中相关表述必须停留在"方案已预注册"，
不得写成"现场验证表明"。
