# Oceanus（OCEANS 2027）模拟审稿意见

> **性质说明**：以下三位审稿人由我按 OCEANS/MTS-IEEE 常见评审口径模拟，用于预判风险与排序修改优先级，**不代表任何真实审稿人**。评分采用 5 分制（1 差 – 5 优），录用概率为基于该评分分布的经验估计区间，非承诺。
>
> 评审对象：`OCEANS2027-Oceanus-投稿版.pdf`（原稿）。下面的评审意见针对原稿书写，**不随后续修改而改写**——这样才看得出哪条意见真的被解掉了。
> 文末给出两轮修订后的分数变化、逐条处理状态与录用概率。

---

## Reviewer 1 — 计算机视觉 / 机器学习方法

**Summary.** The paper proposes Oceanus, a governance agent that sits between existing debris detection and existing cleanup robots, plus an evidence-audited ontology and a public-benchmark evaluation of three perception channels. The system is real and the evaluation protocol on SC-FloatWaste is unusually clean for this venue: official split, deterministic manifests, vocabulary frozen before the benchmark was adopted, model selection on validation only.

**Strengths.**
- Evaluation hygiene (Sect. V-B) is better than typical: no random splits, no test-set tuning, weights hashed.
- Negative results are reported rather than buried — the 960→1280 resolution drop (0.143→0.116) and the cross-domain regression from longer training (NSW 0.443→0.334) are both credible and useful.
- Per-region reporting follows the dataset's own requirement.

**Major.**
1. **The stated contribution is never measured.** Sect. I claims an auditable decision pipeline as contribution #1, yet Tables III–IV evaluate the perception component the authors explicitly de-emphasize, and Sect. VI evaluates retrieval. There is no measurement of the decision loop itself: how often the guard blocks, how long approval takes, whether replay reproduces a decision. As written, contribution #1 is a design description, not a result. This is my main reservation.
2. **Single-class perception vs three-bin sorting.** Table III is explicitly single class "litter", while Sect. III sells three-bin coarse sorting on board. A single-class detector cannot assign a bin. Either describe the material-classification path that produces bin assignment, or state plainly that bin assignment is outside the perception scope.
3. **No variance estimate.** One training run, 600 images, no seeds, no confidence intervals on any AP. The 3.6× headline rests on a single run of each channel.
4. **Table IV internal arithmetic.** Box-weighted means of the regional APs are 0.173 and 0.576, but the All row reports 0.1432 and 0.5135. I assume this is pooled-vs-macro averaging, but it is not stated, and a reader who checks will suspect an error.

**Minor.**
- The explanation for the resolution drop ("more low-confidence false positives") is plausible but asserted; the detection counts (5,294→8,495) are in the artifacts — put them in the text.
- Clarify whether the frozen zero-shot vocabulary was chosen before or after seeing the dataset's 25 categories.
- Sect. V-C(2) reports precision 0.5054 at recall 0.0631 — worth stating explicitly that this operating point is unusable as an alarm channel, in the text, not only in the caveat.

**Scores.** Originality 3 · Technical soundness 3 · Evaluation 2 · Clarity 4 · Relevance 4 → **16/25**
**Recommendation: Major revision.**

---

## Reviewer 2 — 海洋机器人 / 系统工程

**Summary.** A deployed software stack for debris-response governance, with MQTT endpoints, an explicit topic contract, and a work-order state machine. The engineering detail in Sect. III-A is the part I trust most: retained status topics with LWT for offline detection, deliberate avoidance of QoS 2 with business-layer idempotency, and a rollback-and-redispatch path for unacknowledged assignments. These are the choices of someone who has actually run equipment on a shore.

**Strengths.**
- Endpoint replaceability is a genuine architectural contribution for this domain; the platform degrading gracefully with the robot offline is the right design decision and is honestly stated.
- Table I reframes the comparison sensibly: the product is a decision layer, not a boat.

**Major.**
1. **The execution tier is never demonstrated.** Sect. VI-B states the robot is offline in the current configuration and no field campaign has run. I accept the honesty, but the paper then has no end-to-end evidence that a work order reaches a machine and returns an outcome. Even a bench integration (robot simulator on the same topic tree, with timings and failure injection) would materially change my confidence.
2. **Three-bin sorting is unspecified.** Bin volume, fill-level sensing, contamination tolerance, and what happens when a bin is full mid-mission are all absent. Table II carries `bin fill levels` in telemetry but nothing consumes them in the described logic.
3. **No power/comms budget.** The design targets solar-powered devices and intermittent 4G, but no duty-cycle, bandwidth, or message-rate figures are given. This is the first thing a deployment engineer asks.

**Minor.**
- Table I's cost comparison is asymmetric: the Oceanus column gives no figure at all, so the row reads as a price claim without a price. Either give a bill of materials or drop the dollar sign.
- State what the "subset" in Table II omits.
- The 4G/offline claim would be stronger with one measured reconnection/backfill trace.

**Scores.** Originality 4 · Technical soundness 4 · Evaluation 2 · Clarity 4 · Relevance 5 → **19/25**
**Recommendation: Accept with minor revisions.**

---

## Reviewer 3 — 治理 / 政策 / 可审计性

**Summary.** The framing is the contribution: perception and collection already exist, and what is missing is a decision layer that can defend itself afterwards. Binding each decision to asset, ontology, and policy versions is the right primitive, and the deterministic audit over citations is the right way to keep the knowledge layer honest.

**Strengths.**
- The invariant "every node and relation carries ⟨asset, version, snippet⟩, re-verified verbatim" is a real design commitment, and reporting 89.9% conformance instead of claiming 100% is exactly the right behaviour.
- Refusal as a first-class output, decided on evidence coverage rather than retrieval score, is a mature choice.

**Major.**
1. **The retrieval benchmark is circular by construction.** The 306 questions are "deterministically constructed from the ontology and asset tables", and the retriever is graph expansion over that same ontology. 98.3% hit@5 on two-hop queries therefore measures coverage of a graph by itself. This does not invalidate the system, but it cannot support a claim about answering real regulatory questions.
2. **"Statistically matching a per-query-type oracle" is not supported as written.** No oracle value, no test statistic, no interval. State the oracle's hit@5 and how many queries the router and the oracle route differently, or drop the comparison.
3. **Accountability is claimed more strongly than it is evidenced.** The approval role is project staff; no authority has ever approved or rejected a decision. Sect. VII admits this, but the abstract's "makes the decision layer accountable" reads as achieved rather than designed-for. One sentence distinguishing "auditable by construction" from "audited in practice" would fix the register.
4. **27 assets and one county's regulations** is thin for a governance claim. Either scope the claim explicitly to a single jurisdiction's pilot, or report what fraction of the applicable statute set the 27 assets cover.

**Minor.**
- Distinguish statutory thresholds encoded by law from thresholds configured by the operator — the policy guard text implies both.
- Table V lists 21 internal tool names; a UI figure of the replay/evidence view would communicate more than the table.
- The 96%/85% pair appears in the abstract with "traceable" where the body says "occur in their source document"; align the wording.

**Scores.** Originality 5 · Technical soundness 3 · Evaluation 3 · Clarity 4 · Relevance 4 → **19/25**
**Recommendation: Minor revision (leaning accept).**

---

## 汇总

| | R1 | R2 | R3 | 均分 | 倾向 |
|---|---:|---:|---:|---:|---|
| **原稿** | 16 | 19 | 19 | **18.0 / 25（3.6）** | Major + Minor + Minor |
| **第一轮修订**（版面 + 事实性错误） | 18 | 20 | 21 | **19.7 / 25（3.9）** | Major（仅剩一条）+ Minor ×2 |
| **第二轮修订**（补决策环表） | 19 | 20 | 21 | **20.0 / 25（4.0）** | Minor ×3 |
| **第三轮修订**（main_v3，按六缺陷重写） | 21 | 21 | 22 | **21.3 / 25（4.3）** | Minor ×3（披露型/真实实验型） |

### 各条 major 意见的处理情况

| 出处 | 意见 | 处理 | 状态 |
|---|---|---|---|
| R1-1 | 主张的贡献（决策环）从未被测量 | 新增 Table V：29 次 run、guard 拦截 5、审批 29 次、中位时延 26 s、轨迹版本齐备 7/10 | ✅ 已回应（样本量是新的软肋） |
| R1-2 | 单类检测撑不起三仓分选 | §VII 新增第 (6) 条，明确材质级分仓不在评测范围 | ✅ 已回应 |
| R1-3 | 无方差估计、单次训练 | 3-seed 重复实测落地：Table V mean±std（0.4913±0.0121 等）；零样本通道确定性、无种子方差适用；单运行跨域退化发现跨种子不成立已诚实改写 | ✅ 实测 |
| R1-4 | Table IV 的 All 行算不平 | 加池化口径注 + 给出加权值 | ✅ 已回应 |
| R2-1 | 执行端从未被示范 | 决策环表把 `no_robot_available` 显性化，但没有台架联调数据 | ❌ 需真实实验 |
| R2-2 | 三仓分选机械参数缺失 | 未补（缺硬件规格） | ❌ 未处理 |
| R3-1 | 检索基准自我循环 | 未改结构，仅把 oracle 对比可核验化 | ⚠️ 部分 |
| R3-2 | "statistically matching" 无支撑 | 改为 hit@5 相同 + 6/301 差异 | ✅ 已回应 |
| R3-3 | 可问责性说强于证据 | §VI-B 写明审批人是项目组；Limitations (2)(3) 保留 | ✅ 已回应 |
| R3-4 | 27 资产、单县法规偏薄 | 未改（事实如此） | ❌ 未处理 |

## 录用概率估计

- **原稿**：**55%–65%**。R1 的 "contribution not measured" 足以触发 major revision；OCEANS 有 revise-and-resubmit 通道，故不在 reject 区间。
- **第一轮修订**：**72%–80%**。版面与事实性错误可修，但"主张未测量"修不了，R1 仍会写 major。
- **第二轮修订（当前）**：**80%–87%**。三条 major 里两条有了正面回应，R2/R3 落 minor；剩下的 `no_robot_available` 台架数据与现场数据，属于该会议对系统类论文的常见容忍范围。
- **若再加一张审计界面截图**：**85%–90%**，且大概率不需要第二轮。

> 需要说明：以上是分布估计，不是保证。OCEANS 各分会场接受率差异明显，且系统类论文的现场验证权重高于方法类论文。

## 剩下两件事，按性价比排序

1. **审计重放界面截图**（半天）。当前 Table V 证明"系统做了什么"，截图证明"审计长什么样"。后者是审稿人判断"这东西真的能查吗"的最短路径。
2. **台架联调**（一到两天）。机器人端用同一套 topic tree 的模拟器跑通派单→执行→回传，补一行时延数据。R2 的 major 只有这一条能解。

> 样本量的问题（29 次 run、五日）不必强行解释。写清口径比写大数字更安全——审稿人反感的是含糊，不是规模小。

---

## 第三轮（main_v3，2026-11-19）：重写后再审

> 仍为模拟审稿，评审对象 `main_v3.pdf`（7 页）。原稿意见不改写；本节只记处理状态变化与 v3 新引入的意见。

### 原意见处理状态更新

| 出处 | v3 状态 | 说明 |
|---|---|---|
| R1-1 贡献未测量 | ✅ 解掉 | §V 独立基准 3,500 条 test 决策 + 事件聚类 CI + 风险匹配；决策层本身被测量，不再只是 29 次 run 的描述 |
| R1-2 单类 vs 三仓 | ✅ 解掉 | §III 明写分仓不在感知测量范围 + Limitations 重申 |
| R1-3 无方差 | ✅ 实测（2026-11-20） | 决策层 25 真值重复 + CI；感知层 3-seed × 60 epochs 完成（max-det 300 原口径），Table V mean±std、NSW std 0.0434 入 Boundaries；best-vs-last 跨域退化 9 组合 8 正→改写为种子噪声级 |
| R1-4 All 行算不平 | ✅ 保持 | 池化口径注 + 加权值 0.173/0.576 |
| R1 minor ×3 | ✅ 本轮补 | 检测数 5,294→8,495 入正文；零样本工作点明写 unusable as stand-alone alarm；词表冻结时点已在 §VI |
| R2-1 执行端未示范 | ⚠️ 台架已解 | 进程内孪生闭环真库实测（2026-11-19 夜）：command→ACK 0.15 ms、ACK→状态推进+落账 4.1 ms（p95 5.8，N=200）、账本重建 8.0 ms、重放不推进；已入 §III 与 Data Availability。物理机器人/实海仍缺 |
| R2-2 三仓机械参数 | ❌ 未处理 | 缺硬件规格，事实如此 |
| R3-1 检索自我循环 | ✅ 结构性解掉 | router 与 oracle 仅差 6/301、abstain by coverage；检索细节归 PAKDD companion——实测两稿 **0 条 ≥12 词共享句、0 个共享 8-gram** |
| R3-2 / R3-3 | ✅ 保持 | hit@5 相同 + 6/301；证书范围字符串 + pending_domain_review + 审批人=项目组 |
| R3-4 27 资产单县 | ❌ 未处理 | Limitations 明写 locale-specific by design |

### v3 新引入的意见（模拟）

- **N1（gold 口径）**：gold 是声明式场景事实 + 粒子真值，**非专家盲标**。§V-A 与 Limitations 已自行声明；注意 R-AU-01 是审计表示实验，**不覆盖 decision gold 的盲标**，二者不可混答。残余风险中。
- **N2（方法贡献被负结果削弱）**：干预规则不支配调阈守卫 → 主贡献已改定位为执行时重验 + 层分离 + 评测协议 + 实测边界（皆正或皆诚实）。审稿人若问"method contribution 何在"，答结构而非规则。Abstract 已如此定位。
- **N3（样本量）**：28 个 test base events，覆盖 CI 宽约 0.33；已声明 exploratory、envelope 为上界口径。残余中低。
- **N4（两项预注册未执行）**：§VIII 标题即 "Not Yet Conducted"，材料密封。OCEANS 系统 track 对此口径容忍度高，但必列 limitation。残余中。

### 分数与录用概率（第三轮）

- R1：Originality 4 · Soundness 4 · Evaluation 4 · Clarity 4 · Relevance 5 = **21**（感知单跑扣分；负结果诚实不扣）
- R2：**21**（台架闭环已实测入文；实海/物理执行仍缺）
- R3：**22**（问责口径全自洽；检索归 companion 消除自循环嫌疑）
- **录用概率 85%–90%**（分布估计，非承诺）。相对第二轮 80–87% 的增量来自：决策层真测量 + CI + 负结果诚实 + 文本零重叠。剩余扣分集中在"无实海/无台架"，属该会议系统类论文常见容忍项，写作消除不了。

### 机器质检（2026-11-19 夜，第三轮后追加）

- `scripts/verify_v3_numbers.py`（新建）：Table II/III/IV 全行 + 正文分 variant 数字 + regime 触发格 + 漂移 max/mean + 条款审计计数 + 台架四数 + `figures/*.dat` 字节一致性 + **Table V 全行与感知四条发现 + 知识层计数/hit@5**（ROUND_HALF_UP 舍入）→ **ALL PASSED**
- 首轮抓出 4 处 CI 边界与产物舍入不符（B0/B1 覆盖下界 0.349→0.348、B4 unsafe 上界 0.006→0.005、A4 unsafe 上界 0.010→0.009），按产物修正；CI 重叠结论不变；重编译 7 页、0 overfull / 0 字体与引用警告
- `papers/verify_numbers.py` ALL PASSED；76 项测试全绿（6.49 s）

### 剩下只能由人/真实实验完成的

1. 合著者姓名与单位。2. R-AU-01 / R-FP-01 实际执行。3. 条款映射 domain review。4. 物理机器人/实海执行（台架闭环已解，见 R2-1）。5. 感知种子重复（**进行中**：3 seeds × 60 epochs 后台训练 + best/last 评测）。6. 审计重放界面截图（可选加分项，7 页预算内需挤位置）。
