# Oceanus 投稿修订说明（2026-11-04 · 第二轮）

- 源文件：`main.tex`（原稿，保留不动）
- 修订版：`main_rev.tex` → `main_rev.pdf`（**5 页，0 error / 0 overfull / 0 未定义引用**）
- 编译：`pdflatex main_rev.tex`（两遍）
- 配套：`MOCK_REVIEWS.md`（模拟审稿 + 逐条回应）、`scripts/export_decision_loop_metrics.sql`（指标导出）

---

## 一、逐条变更

### 第一轮：版面与事实错误

| # | 位置 | 原问题 | 改法 |
|---|---|---|---|
| 1 | Abstract | 272 词，超 IEEE 250 上限；含"we report honest boundaries throughout"等元话语 | 重写为 **230 词**，量化事实一个不少 |
| 2 | §V-B | 原文"the official validation split (400 images)"——**官方 val 实为 796 张**，400 是自取子集。审稿人下载数据集即可证伪 | 改为"官方 val 796 张，取其中确定性 400 张子集（1,490 框）" |
| 3 | §V-B | 训练配置缺失 | 补 60 epochs / imgsz 1280 / batch 4 / AdamW / 33 min / RTX 5060 |
| 4 | Fig. 2 | `blocked` 压在 guard 边框；`replay` 标签脱线成残字 `eplay` | 重画：间距 0.55/1.15cm；replay 走正交折线垂直进入 Audit log 底边 |
| 5 | Table IV | All 行与分区加权均值差 3–6 个点 | 加池化口径注，并给出加权值 0.173 / 0.576 |
| 6 | Table I | 成本对比不对称 | 改为 software layer 表述 + 表注说明二者非同类商品 |
| 7 | §VI-A | `statistically matching an oracle` 无统计量 | 改为可核验：hit@5 同为 97.0%，301 条中仅 6 条路由不同 |
| 8 | §VII | 单类检测与三仓分选口径缺口 | 新增第 (6) 条 |
| 9 | 参考文献 | [2] 6 位作者只列 4 位；[6] 混排；[10] 作者误作 O. Wu；网络资源无访问日期 | 全部修正；[10] 改 **Y. Wu**（数据集 BibTeX `author = {Wu, Yujiao}`） |

### 第二轮：把"主张未测量"补上

| # | 位置 | 变更 |
|---|---|---|
| 10 | 标题 | 去掉 "LLM"：*Oceanus: An Auditable Governance Agent for Marine Debris Response in Aquaculture Zones*。原标题保留为注释，可一行还原 |
| 11 | §IV 新增段 | "Where the model sits"：规划器是确定性代码、LLM 规划适配器出厂关闭，并写成设计理由（采样温度会变的规划器无法重放）；LLM 用在 QA 与离线本体抽取 |
| 12 | Table V（新） | **决策环实测表**：29 次事件触发 run / 12 成功 8 失败 9 取消 / guard 拦截 5（17.2%）/ 审批 29 次、20 批准 9 取消 / 审批中位时延 26 s / run 中位时长 26 s / 轨迹 10 条、7 条版本齐备（70%）/ 每轨迹 4.1 条引用 |
| 13 | §VI-B 新增段 | 一句话交代这 29 次 run 的来源与口径（五日验收活动、执行端离线、审批人是项目组而非监管方） |
| 14 | Table VI（原 MCP 明细） | **删除**，改为正文一句分类概述（知识 7 / 决策证据 2 / 事件 2 / 工单 3 / 看板 1 / 运行时 6）。21 个内部工具名对读者零信息量，腾出的版面给了 Table V |
| 15 | Data Availability | 补 `https://github.com/Liiiyonx/seahawk` |
| 16 | 新增脚本 | `scripts/export_decision_loop_metrics.sql`——只读导出上述指标，可复算 |

## 二、Table V 的数字来源与口径

数据不是估的，是从本机在跑的 `seasight-postgres` 容器里查出来的（纯 SELECT）：

```bash
docker exec -i seasight-postgres psql -U seasight -d seasight -f - \
  < scripts/export_decision_loop_metrics.sql
```

| 指标 | 值 | 取自 |
|---|---:|---|
| runs | 29（全部 `trigger_type=event`，2026-10-06 ~ 10-10） | `t_agent_run` |
| succeeded / failed / cancelled | 12 / 8 / 9 | `t_agent_run.status` |
| policy_denied | 5（17.2%） | `termination_reason` |
| 其他失败 | 2 `no_robot_available` + 1 `task_conflict` | 同上 |
| approvals | 29（20 approved / 9 cancelled / 0 rejected / 0 pending） | `t_agent_approval` |
| 审批中位时延 | 26 s | `decided_at - requested_at` |
| 轨迹版本齐备 | 7 / 10（70%） | `t_decision_trace` 两版本列均非空 |
| 每轨迹引用数 | 4.10 | `t_decision_evidence` |

**两处刻意保留的"不好看的数字"**：

1. **70% 版本齐备**——3 条轨迹缺 ontology 或 policy 版本。我原想写"早于版本绑定迁移"，但查了时间分布：缺版本的恰恰是 10-23/10-24 的**较新**记录，不是历史遗留。所以正文只陈述事实、不编原因。
2. **26 s 审批时延**——说明审批是项目组在队列里快速点过的，不是监管方逐条研判。正文写明 "issued by project staff, not by an authority"，与 Limitations (2) 同一套口径。

## 三、标题去掉 "LLM" 的依据

仓库里所有部署配置都指向"规划器不开 LLM"：

| 证据 | 内容 |
|---|---|
| `backend/app/core/config.py:105` | `agent_model_adapter_enabled: bool = False` |
| `docker-compose.yml:189-192` | `AGENT_MODEL_ADAPTER_ENABLED: ${...:-false}`、`AGENT_MODEL_NAME: ${...:-}` |
| `deploy/docker-compose.fire.yml:81` | `KNOWLEDGE_LLM_ENABLED: "false"` |
| `backend/.env` | 只有 `ASSISTANT_MODEL_*`（DeepSeek `deepseek-chat`），无 `AGENT_MODEL_*` |

结论：线上跑的是确定性规划器，LLM 在问答层与离线本体抽取。标题写 "LLM Governance Agent"、正文写"规划确定性"，是自相矛盾，审稿人一定抓。

**若你确认线上 systemd 注入了 `AGENT_MODEL_*`**：把 `main_rev.tex` 第 24 行注释里的原标题换回，并把 §IV 那段改成"规划器调用 X 模型、temperature 0"，其余不动。

## 四、第三轮：格式全面对标顶会

| # | 项 | 处理 |
|---|---|---|
| 17 | **PDF 内链跳转**（你问的"点那里能跳"） | 引入 `hyperref`：正文 `[1]`–`[11]` 可点跳到参考文献、`Fig.`/`Table`/`Sect.` 可点跳转、6 个 URL 可点开 → **22 个内部跳转 + 6 个外链** |
| 18 | **阅读器书签栏** | `bookmarksnumbered` + `bookmarksopen`：左侧目录树 17 条（I、II、III-A…VIII），点章节直达 |
| 19 | **PDF 元数据** | 原来 title/author/keywords 全空；现填 title / author / subject / keywords，阅读器标题栏与文件属性都正确 |
| 20 | **页码** | 原来五页全无页码；现底部居中 1–5（含首页，`\thispagestyle{plain}`） |
| 21 | **字体编码与微排版** | `fontenc T1` + `microtype`：断词更准、行距更匀；Underfull 从 2 处降到 1 处，Overfull 0 |
| 22 | **Index Terms 字母序** | IEEE 规范要求字母序，原为随意排列；已重排 |
| 23 | **图表必须被正文引用** | 查出 **Table II（MQTT）和 Fig. 1 从未在正文被引用**——这是排版检查必挑的硬伤；已补 `(Table~\ref{tab:mqtt})` 与 `(Fig.~\ref{fig:arch})` |
| 24 | **图 1 重画** | 原图只占版心 2/3、两侧大片空白；改为三栏铺满、加 `detections / work order / outcomes / evidence` 四个方向标签、知识层浅灰底 |
| 25 | **作者位改为多作者** | 按"非独著"改为 `Yongxiang Li, \todo{...}`，第二/第三作者待填 |

## 五、仍然缺的

1. **合著者姓名与单位**。当前 byline 是 `Yongxiang Li, [TODO: second author, third author]`（红色）。给我名字和单位，我 1 分钟填好；若跨单位要加 `\IEEEauthorrefmark`。
2. **一张审计重放界面截图**。Table V 说"系统做了什么"，截图说"审计长什么样"，两者互补；第 5 页右栏还有余量。
3. **现场数据**。这是 Limitation (1)，文字解决不了。

## 六、如果你只信一句话

这版把审稿人最可能写的那句 "the contribution is described but not measured" 变成了**可以被反驳的**——正文里有了一张表、七个数、一条明确口径。样本只有 29 次 run，但远好过零。

---

## 七、第四轮（main_v3，2026-11-19）：按六项审稿缺陷重写，全部数字来自实跑

- 新文件 `main_v3.tex` → `main_v3.pdf`（**7 页，0 error / 0 overfull / 0 字体与引用警告 / 0 未定义引用**；14 条 underfull hbox badness 提示为双栏段落松行的外观性提示，非错误；在 outline.md 的 6~8 页预算内）
- `main.tex`、`main_rev.tex` **保留不动**；`figures/*.dat` 为评测产物原样拷贝
- 评测产物：`artifacts/evidence-gate-eval/`（run_manifest / results / risk_matched / sensitivity / reobserve_regime_map / drift_approximation_check / clause_mapping_audit；git commit 6845009）
- 投稿预检（2026-11-19）：US Letter 612×792pt；17 个字体条目全嵌入；PDF 元数据 + 24 条书签；摘要 189 词（<250）；全部图表被正文引用；红线自查过（无"首个"类主张、检测仅公开基准口径、本地空测试集如实声明、§VII 加 PAKDD  companion 分工句）；`test_evidence_gate / test_static_guards / test_agent_policy / test_dispatch_engine` 共 76 项测试全绿
- 再审稿轮（2026-11-19 夜）：与 PAKDD companion 稿文本重叠实测 **0 条 ≥12 词共享句 / 0 个共享 8-gram**；`papers/verify_numbers.py` ALL PASSED；补四处披露（感知 single run 无种子方差、分仓不在感知测量范围、零样本工作点不可作独立报警通道、分辨率下降检测数 5,294→8,495）；Fig.2 风险目标标签改右端向内锚定消除裁剪；MOCK_REVIEWS.md 追加第三轮（21/20/22，模拟录用概率 85–90%，非承诺）
- 台架闭环实测（2026-11-19 夜，R2-1）：`scripts/bench_twin_loopback.py` 复用 WP-14E 孪生构造，对**临时 initdb 簇（5433、trust、用后即删）**真库测量：command→ACK 中位 0.151 ms（p95 0.253）、ACK→状态推进+落账中位 4.069 ms（p95 5.793）、账本重建 210 行 8.013 ms、重放判重 4.156 ms；N=200（warmup 10），单事件循环+连接池；200 轮 NEW+navigating+账本 new 全断言通过，重放 DUPLICATE 不推进。产物 `artifacts/bench/twin_loopback_latency.json`；§III 与 Data Availability 已入文（7 页保持）。边界：无 broker、无物理机器人，台架非实海
- 感知种子重复（R1-3，**2026-11-20 已完成**，见第八节）：`scripts/run_seed_repeats.sh` 以当前栈（torch 2.9.1+cu128 / ultralytics 8.4.115）fresh 60 epochs × seeds 0/1/2（超参同原 args.yaml：batch 4 / imgsz 1280 / patience 15 / close_mosaic 10 / amp / deterministic），训后对 best+last 各跑 test 隔离评测；产物将落 `artifacts/metrics/public_floatwaste_yolo11_test_seed{s}_{best,last}.json`；完成后 Table V 有监督行改 3-seed mean±std、跨域退化发现改 best-vs-last 跨种子口径，零样本通道冻结不动。**评测口径钉死**：原 yolo11 评测命令为 `--conf 0.001 --max-det 300`（产物 command 字段可查）；runner 首遍评测漏 `--max-det`（默认 100 会截断检测、破坏可比性），故另备 `scripts/eval_seed_repeats_maxdet300.sh`，在 SEED_REPEATS_ALL_DONE 后以原口径重跑 6 评测覆写 JSON（每条约 36 s），再跑 `scripts/analyze_seed_repeats.py`
- v3 数字自动核验器（2026-11-19 夜）：`scripts/verify_v3_numbers.py` 机器比对 Table II/III/IV 全行、正文分variant数字、regime 触发格、漂移 max/mean、条款审计计数、台架四数、`figures/*.dat` 与产物字节一致性，**并覆盖 Table V 全行 + 感知四条发现（工作点 P/R/FP/FN、检测数、分区域 mAP 与图像/框数、ep14 早期检查点、盒加权均值）+ 知识层计数与 hit@5/6-of-301**（舍入按 ROUND_HALF_UP，与稿一致）→ **ALL PASSED**。首轮抓出 4 处 CI 边界与产物舍入不符（B0/B1 覆盖 CI 下界 0.349→0.348、B4 unsafe CI 上界 0.006→0.005、A4 unsafe CI 上界 0.010→0.009），已按产物修正并重编译（7 页保持）；CI 重叠结论不受影响

| # | 缺陷 | v3 处理 |
|---|---|---|
| 1 | 贡献只描述未测量 | §V 独立决策基准：190 场景 × 25 真值重复 = 3,500 条 test 决策，事件聚类 bootstrap 2,000 次；Table II 全行带 95% CI |
| 2 | 无基线、"全拒即安全"混淆 | B0–B4 / M5 / A1–A4 十系统 + 风险匹配协议（Table III、Fig. 2）；注明 envelope optima 是上界而非可部署配置 |
| 3 | 金标准口径不清 | oracle = 粒子真值期望损失最小化，独立于门控自身的高斯近似；明示 gold 为声明式场景事实，**非专家盲标**（专家盲标列为待验证层） |
| 4 | 审计主张无人因实验 | §VIII R-AU-01 预注册：P/B/B+ 三条件 × 3 案例集拉丁方，12 人 432 判断，双向 H4；**未执行**，材料齐备 |
| 5 | 无现场验证 | §VIII R-FP-01 预注册：2 点 × 3 断面 × 3 站、324 观测槽、RTK + 漂流标；离线影子决策带 `_assert_no_live_path()`；**未执行** |
| 6 | 标题与确定性规划器矛盾、条款授权类别错误 | 标题改 *Execution-Time Evidence Gating…*；§III 明示规划器确定性、LLM 仅在问答层；Table I 六条款**零授权**（Art. 371 为倾倒禁止却被当收集依据），scope 用字母 D/C/I/E 精确表示 |

**负结果（本版诚实核心）**：M5（延迟感知期望损失干预）在风险匹配下**不支配**调阈守卫 B3——@unsafe≤0.02：B3 覆盖 0.6578 / 成本 6.23 vs M5 0.6472 / 8.18；@0 风险：B3 可行（0.5278）、M5 不可行（min 0.000392）。M5 唯一可辩护优势是未调参默认下等覆盖更便宜（5.48 vs 6.17）。主动补证在本 regime 边际（M5 5.48 ≈ A4 5.50；仅 obs cost 0.25 且 L_missed≥10 时 24 格中 5 格触发）。Abstract 与 §V-F 明写。

**正结论**：执行时重查是主导效应（B2 0.4050 → B3 0.0042，约 100×，且覆盖反升 0.4539 → 0.6478）；层分离不可或缺（B0/B1 最小风险 0.0577 / 0.0461，任何目标下不可行）；延迟感知把无效补证降约 15×（A1 0.107 vs M5 0.007）。

**口径注**：Table IV 为审批延迟的 uniform override（基准默认按案例异质 600–1500 s），caption 明示 1800 s 行不是 Table II 的工作点；漂移为场景模型（max|Δp|=0.032），非海流预报；证书仅证明 conformance_to_declared_clause_mappings_and_trusted_inputs。

**仍缺**：合著者姓名；R-AU-01 / R-FP-01 的实际执行（已预注册、材料与脚本齐备）；条款映射仍 pending_domain_review。

---

## 八、第五轮（2026-11-20）：引用补齐 + 文献逐条核查 + 3 种子落地 + 图表顶刊级打磨

**引用补齐（主张→文献）**：新增 7 处正文引用 + 2 处复引——safe RL survey 与 shielding（Related work）、event-clustered bootstrap（efron1979 + cameron2015，§V-A）、matched-risk 比较（geifman2017，§V-B）、all-point interpolation AP（everingham2010，Table V caption）、dataset shift（quinonero2009，§VI finding 4）、reproducibility/seed variance（pineau2021，§VI Boundaries）、selective prediction 复引 geifman2017（§VII）。

**文献逐条真实性核查（24 条全过）**：
- `hitl` 原条目疑似虚构（venue/作者错配 ACM Computing Surveys）→ 核实真 paper 为 X. Wu, L. Xiao, Y. Sun, J. Zhang, T. Ma, L. He, "A survey of human-in-the-loop for machine learning", *Future Generation Computer Systems* 135:364–381, 2022（DOI 10.1016/j.future.2022.05.014），整条重写
- `scfloatwaste` 卡片所 claim 的 Zenodo DOI 10.5281/zenodo.21934286 实测 404（doi.org 与 zenodo.org 双路；疑为 draft deposit），且卡片 bibtex 的 author/venue/year 为 PLACEHOLDER pending publication → 改引 HF URL（卡片明示 title/licence/URL 为 final），"Y. Wu et al."、2026（accessed revision）、删 DOI；Data Availability 同步删 DOI
- `kroll2017`（实 7 作者）/`lewis`（实 12 作者）/`agentsurvey`（实 13 作者）按 IEEE >6 作者规则改首作者+et al.；agentsurvey 补 art. no. 186345
- 新增 6 条逐条核实：efron1979（Ann. Statist. 7(1):1–26）、cameron2015（J. Human Resources 50(2):317–372）、garcia2015（JMLR 16(42):1437–1480）、everingham2010（IJCV 88(2):303–338）、quinonero2009（MIT Press 编著）、pineau2021（jmlr.org 核实 22(164):1–20）
-  bibliography 重排为**首次引用顺序**（IEEE 要求），label 宽度 {10}→{24}；mcp/yolo11 官方 GitHub org/repo 页核实

**3 种子落地（R1-3 闭环）**：6 评测以原口径 `--conf 0.001 --max-det 300` 重跑完毕（exit 0）→ `scripts/analyze_seed_repeats.py` → `artifacts/metrics/seed_repeat_summary.json`。Table V 有监督行改堆叠 mean±std（0.4913±0.0121 / 0.3276±0.0171 / 0.5281±0.0160，early-stopping checkpoint）；finding (1) 3.6×→3.4×（0.143→0.491）；**finding (4) 诚实改写**：单运行 best-vs-last 跨域退化跨种子不成立（last−best 9 组合中 8 正，例外 NSW seed2 −0.033），改为"checkpoint 选择属种子噪声级 + 区域 gap 本身是 dataset shift"（0.6896/0.3491/0.4256，盒加权 0.566）；Boundaries 改"有监督 3 种子 mean±std、零样本确定性无种子方差适用、NSW std 0.0434 意味着单运行区域差异不 resolved"。验证器同步：T5 seed mean/std、prose(1)/(4)、pos-count/exception、盒加权、NSW std → **ALL PASSED**。`docs/competitions/public-floatwaste-benchmark.md` §4 加取代注记（旧单运行数字保留为历史口径）。

**图表顶刊级打磨**：
- Fig. 2：Okabe-Ito 色盲安全 palette（B2 #D55E00 / B0 #E69F00 / B1 #CC79A7 / B3 #0072B2 / B4 #56B4E9 / M5 black）；**图例移轴外上方 3 列**——原半透明图例遮住了 B2 高风险段（y≈0.40–0.57）且 `\addplot+` 的默认 cycle list 在标记内嵌套异色小点，改 `\addplot` 显式 color+mark 后消除；轴高 5.1→4.8cm 补偿图例高度
- Fig. 1：三出口语义浅色填充（DENY red!8 / Insufficient orange!10 / HUMAN blue!8）
- Table II / IV：Cost 列 `\phantom{0}` 小数点对齐（验证器 normalization 同步先剥 phantom 再剥 textbf）
- Table V：堆叠 mean±std（\shortstack[r]，std 用 \tiny），caption 注明 3 种子与零样本确定性
- Table I / III 复核 booktabs + small-caps caption 无误；regime heatmap 不新增（7 页预算已满，Finding 5 通过 prose + 24 格扫描数字表达）
- 编译 **7 页 / 0 error / 0 overfull / 0 undefined**；逐页渲染目视确认图例不遮数据、标记单色、表格对齐

`main.tex`、`main_rev.tex` 依旧保留不动。

## 九、第六轮（2026-11-20）：语言降 AI 味 + 降查重

**降 AI 味（全文 prose 改写，数字/引用/锚点/红线披露一律不动）**：
- 删除 meta-theater 与自我表彰式措辞：`candidly`、`we say so`、`We stress what these labels are`、`rather than decorative`、`we report rather than average away`、`Refusal is a first-class output`、标题 `Perception, Honestly Measured`→`Perception on a Public Benchmark`、Finding 5 标题去 `and we say so`。
- 去掉公式化 bold  takeaway（F3 的 "The proposed expected-loss rule does not beat…"、F5 的 "We therefore do not claim…"、§VIII 的 "Neither has been run" 等改普通陈述句），保留信息量与红线含义。
- 削减 em-dash 堆叠与 uniform 句节奏：摘要、引言三段、贡献四条、Related work 四段、§III/§IV、§V findings、§VI–§IX 逐段重写，长短句交错、开头多样化。
- 摘要改写后 **208 词**（<250 上限）；残留 AI 标记扫描全 0。

**降查重（k=8 word n-gram，`scripts/check_v3_overlap.py`）**：
- 语料 = 伴投 PAKDD（main.tex / main_elsevier.tex）+ 自用旧稿（main.tex / main_rev.tex）+ 24 篇公开源全文（`artifacts/originality-check-20261116/source_text/`）。排除 bibliography/表格/图/公式（惯例）。
- 结果：**公开源 24 篇全 0 重叠**；**伴投 0 重叠**（原 2 处 router/abstain 短语已改写）；自用旧稿自重复由 3.82%/4.92% 降至 **0.56%/0.62%**，剩余仅为验证器锚点数字（89.9% 引用核验、100 nodes/200 relations/27 assets、97.0% hit@5 等）与数据集/训练配置事实枚举（7,906 images/27,583 boxes、60 epochs/imgsz1280/batch4/AdamW），属不可改写的诚实下限。
- 产物：`artifacts/originality-check-20261120/v3_overlap_results.txt`。
- 改写只动非锚点 prose；所有 pinned regex 骨架（prose(1)-(4)、T5 seed 行、knowledge 百分比/hit@5/six-of-301）逐字保留 → 验证器 **ALL PASSED**。

**复核**：编译 **7 页 / 0 overfull / 0 undefined**；`verify_v3_numbers.py` ALL PASSED；摘要 208 词。`main.tex`、`main_rev.tex` 依旧保留不动。

## 十、第七轮（2026-11-20）：格式全量检查与极致优化

**编译警告清零化**：underfull 15→4  mild（badness 1389/1629/1990/2368，正常松行、非白河）；**0 overfull / 0 undefined / 0 font warning**；双编译稳定 7 页。

**代码标识符断行**：全局 `\let\origunderscore\_ \renewcommand{\_}{\origunderscore\allowbreak}`——下划线处可断行且**不插 hyphen**（hyphenat htt 方案试后否决：会把 `conformance_to_…` 断成带连字符的误导形态）。topic tree、work-order 状态链、`pending_domain_review`、证书 scope 长标识符在 p2/p4/p6 目视确认断行干净、无可见空格。

**hyperref 相机-ready**：`hidelinks`（链接全黑）；PDF metadata title/author 正确；24 条章节书签、60 条内部引用链接可用。

**标题排布**：三行手动平衡（`...Gating for\ Auditable Marine Debris Response\ in Aquaculture Zones`），无孤词行。

**记号统一**：Table V 表头 `mAP@0.5 / mAP@0.5:0.95 / best-F1`，与正文 prose 记号一致。

**末页双栏平衡**：自然流左栏止于 [4]、右栏止于 [24]，差 191pt；`\IEEEtriggeratref{4}` 更差（214pt）否决；定稿 `\IEEEtriggeratref{2}` → 左栏=References 标题+[1]、右栏=[2]–[24]，差 **65pt**（pymupdf blocks 测量，排除页脚；trigger{1} 会孤行标题，否决）。

**逐页目视（140dpi 全 7 页）**：表题上方 small-caps / 图题下方、Fig.2 图例不遮数据、表格小数点对齐、正文无白河、双栏齐平、红色 `\todo{second author, third author}` 为故意保留的合作者占位。

**复核**：`verify_v3_numbers.py` ALL PASSED；`check_v3_overlap.py` 公开 0 / 伴投 0 / 自用旧稿下限不变（TOTAL 55/4643）；7 页。`main.tex`、`main_rev.tex` 依旧保留不动。

**终检与投稿包同步（第七轮附加）**：
- 审稿人视角全文语义终检：摘要↔正文↔五表数字交叉全过（含派生算术：94/(94+92)=0.5054、94/1490=0.0631、5/29=17.2%、432=12×36、324=2×3×3×6×3、21=7+2+2+3+1+6）；Fig.1/2、Table I–V 均被正文引用；引用首引顺序 1–24；en-dash/minus/记号统一；TODO 仅故意保留的合作者占位。
- **Data Availability 外部声明核实**：github.com/Liiiyonx/seahawk 公开 200，但 pinned commit 6845009 未推送（commit 页 404）→ 措辞改 "pinned to commit … of … and released there upon submission"（release-time 诚实口径，与伴投 preprint 口径一致）。**推送需用户明确授权，列入待办**。
- 桌面投稿版 PDF 已同步定稿（旧版 10-26 备份于 `D:/seahawk-work/OCEANS2027-Oceanus-投稿版_20261026_backup.pdf`）。
- 复核：7 页 / 0 overfull；verifier ALL PASSED；查重 55/4646 不变；末页栏差 77pt。

**相机-ready 技术合规 + 校对（第七轮附加 2）**：
- PDF 合规：US letter 612×792pt；17 字体全 Type1 嵌入、**无 Type3**；纯矢量无位图；PDF 1.5。
- 机械校对：重复词/标点/引号扫描全净（命中均为提取伪影或合法形态：et al.,、省略号、页码+列表号、轴刻度）；pyspellchecker 正文拼写未知词逐项复核全为术语/标识符/专名/断行连字伪影，**零真实拼写错误**。

**CFP 合规核对（第七轮附加 3）**：OCEANS 系列作者要求（oceansconference.org 作者页）：正文 4–10 页含图与参考文献、U.S. letter、IEEE 模板 → 本稿 7 页 / 612×792 / IEEEtran 全部满足。提交时人工步骤：IEEE PDF eXpress（当年 conference ID）、版权表、注册、口头报告（缺席撤稿）。OCEANS 2027 专属 CFP 检索未上线，系列要求稳定。

## 十一、审稿人三大攻击闭环（第八轮，2026-11-20）

针对审稿人视角识别的三个攻击，用**真实测证据**闭环（无虚构）：

**攻击1（算法新颖性薄／期望损失规则不支配调优基线）**：新增 **M6 校准门**＝M5 干预＋dev 校准派单阈值（作用于延迟投影 p_exec）。全量基准重跑（25 真值重复，3500 测试决策）。实测：dev 选定阈值 0.5 **复现 M5 可部署点**（Table I 不变）；风险对齐包络上 M6 在**零风险端点严格支配 B3**（覆盖 0.5389>0.5278、代价 6.43<7.20、干预 0.279<0.386），而 M5 解析规则零风险不可达（min 0.00039）；宽松目标下 M6 不最大化覆盖（B3 以 2–8× 更高真实风险换 ≤0.032 覆盖）但每点风险/代价/干预更低。Finding 3 由纯负面改为「解析规则不支配＋校准闭合零风险缺口」；Table III 增 Cov@0.00 列与 M6 行；Fig.2 增 M6 曲线（oiGreen）。摘要/引言/结论同步。**诚实保留**：M6 不普遍最大化覆盖，增益是可达零风险操作点而非测试集调参。

**攻击2（全仿真／法律映射待审）**：①六条款文本对官方 MEE 页面**活体再核验**（raw-page SHA-256 与登记一致、六条逐字 present，`artifacts/standard-clauses/official_reverify_20261120.json`，all_checks_passed）——文本真实性确认，法律解释仍 pending_domain_review（gate §L1 段补句）。②**NOAA GDP drifter 独立尺度比对**（17 轨迹/4070 点/105–125E,15–35N/2023；`scripts/validate_drift_drifters.py`）：区域离散度在 1–8 天滞后约为声明 calm 情景位置不确定度的 **9.5–16.6×**（指示性尺度比对，非同类验证）→ Limitations 如实补「基准为 mild-drift 情景、K_h 需现场按类×海况校准」。

**攻击3（'deployed' 言过其实／端点离线／机器人不在环）**：**SITL 活体端点闭环验收通过**（`verify/arm_chain_e2e/run_e2e.py`，.venv-analysis；修复 NO_PROXY 含 `[::1]` 致 httpx URL 解析崩溃——clean `NO_PROXY=localhost,127.0.0.1`）。真 PostgreSQL17＋amqtt broker＋生产 run_server.py＋生产 arm_bridge（物理抓取 mock）：事件→自动派单→ACK→collecting→done→6 舵机遥测＋轨迹落库→事件 resolved；**32 断言 31 过 1 建议**（派单引擎同类顺路复用优先于距离）。dispatch→done ~8s、桥接收 ~2ms。证据 `runs/20261120_083950`＋`artifacts/bench/sitl_e2e_summary.json`。系统节标题 'Deployed System'→'System and End-to-End Verification'，摘要/引言 'deployed'→'end-to-end verified'，补 SITL 段并明确**非海试**。

**复核**：`verify_v3_numbers.py` ALL PASSED（新增 M6/SITL/drifter/条款活体/headline 校验，Table III 解析升 5 列）；`check_v3_overlap.py` TOTAL 55/5171（公开0/伴投0）；pdflatex×2 → **8 页**/0 overfull/无错误（CFP 4–10 页内）；M6 dat 字节一致拷入 figures/。`main.tex`/`main_rev.tex` 不动。

**待人工**：合作者署名；推送授权（pinned commit 404）；提交时 PDF eXpress/版权/注册/口头；R-AU-01＋R-FP-01 执行；条款法律解释专家审；物理机器人/海试。

## 十二、叙述降倒装／降 AI 味（第九轮，2026-11-20）

按用户要求「不要太多倒装句、AI 味不要太重」对全文叙述做编辑性打磨（**仅改文风，不动任何实测数字与校验骨架**）：

- **倒装句清除**：引言 "Between the two sits an unbuilt layer…" → 直陈 "The missing layer between the two is the decision process that…"；Finding 3 "Nor is this a threshold-selection artifact…" → "This is not a threshold-selection artifact, because…"。全文 `Nor/Never/Rarely/Only/So` 引导的否定/限制倒装已无。
- **双破折号插入语清除**：SITL 段、content/currency gaps、belief、Finding 1/3/4/5、Conclusion 等处的 `---…---` 与句尾拖尾破折号全部改为直陈句／冒号列表／分号。正文 prose 破折号 grep 归零（仅余表格 `---` 占位与 caption ``---'' 合法保留）。
- **伪分裂句／对仗碎句降味**：删除 "is what makes/destroys"、"The reason is" 等 pseudo-cleft；"X, not Y" 式警句式碎句改为完整直陈（如 Finding 4 "Approval waiting time, rather than observation age, destroys the action window."；Finding 5 "The cause is structural: …"）。保留少量有实义的主题句对仗（"The gap is the dispatch threshold, not the intervention."）。
- **校验骨架逐字保留**：`All 32 assertions pass`、摘要 `coverage 0.539 vs.\ 0.528`、Finding 3 `coverage 0.5389 vs.\ 0.5278`、drifter `roughly $9.5$--$16.6\times$ the declared calm`、perception/knowledge 全部 prose 正则锚点未动。

**复核**：pdflatex×2 → **8 页**/0 overfull/无错误；4 处 mild underfull（badness ≤2368，与上轮同）；`verify_v3_numbers.py` ALL PASSED；`check_v3_overlap.py` TOTAL 55/5176（公开0/伴投0，共享 8-gram 数不变、目标串因文风微调略增）。桌面投稿版.pdf 已同步。`main.tex`/`main_rev.tex` 不动。

## 十三、v4 投稿合规收口与实测漂流压力分裂（第十轮，2026-11-29）

**E2 实测漂流分裂已全量完成**：`scripts/run_measured_drift_split.py` 使用 NOAA GDP 浮标拟合的 OU 漂移场替换粒子云真值的运动，逐臂保留或替换门控信念；主臂 A–F 均为 120 个基础事件、600 案例、25 次真值重复（test 11,000 个决策）、2,000 次按基础事件聚类的 bootstrap、11 个系统。A–F 全部有限值、CI、分母与评测数检查通过。对照臂 A 与 `artifacts/evidence-gate-eval-xl/results.json` 全精度 unsafe release 逐位一致（Δ=0），且全部 66 个系统×指标落在稿件表格取整栅格内，证明漂移注入未污染公共评测路径。

**实测漂移场与口径纠正**：17 条轨迹、3,908 个 6 h 速度样本；平均流 0.0778 m/s（流向 285.41°），涡动 σ_v=0.27709 m/s，积分时间 40.817 h，渐近 K_h=11,282.275 m²/s。OU 色散/实测位移在 6–192 h 为 1.13–1.22×。旧 `validate_drift_drifters.py` 按数组索引取滞后，缺测使短滞后被当成 6 h，导致弥散比上界虚高；按时间戳严格匹配后，正文所用 24–192 h 滞后集合为 **9.56–13.75×**，稿件统一写 **9.6–13.8×**，并明确：全部 22 条轨迹共 4,070 个 fixes，实际纳入统计的是其中至少 60 个 fixes 的 17 条轨迹、共 3,927 个 fixes。

**六臂主结果（test）**：

| 臂 | 真值 / 信念 | B2 unsafe | B3 unsafe | M5 unsafe | M5 coverage [95% CI] | Gold beneficial |
|---|---|---:|---:|---:|---:|---:|
| A | 声明 / 声明 | 0.3229 | 0.0128 | 0.0048 | 0.5503 [0.445, 0.644] | 314/600 |
| B | 实测×1 / 声明 | 0.3718 | 0.0184 | 0.1513 | 0.2316 [0.178, 0.288] | 427/600 |
| C | 实测×1 / 实测 K_h | 0.3292 | 0.0000 | 0.0000 | 0.0000 [0.000, 0.000] | 427/600 |
| D | 实测×1 / 实测 OU | 0.3348 | 0.0418 | 0.0063 | 0.2041 [0.167, 0.245] | 427/600 |
| E | 实测×0.5 / 声明 | 0.4472 | 0.0909 | 0.0887 | 0.3205 [0.248, 0.394] | 430/600 |
| F | 实测×0.5 / 实测 OU | 0.4555 | 0.0446 | 0.0014 | 0.3117 [0.260, 0.365] | 430/600 |

**结论与负面结果如实保留**：B 臂证明声明漂移信念在实测真值下不再安全（M5 unsafe 0.1513）；C 臂虽零 unsafe，但覆盖率也是零，不构成可用恢复；D/F 臂说明拟合实测 OU 信念能恢复低 unsafe，却以覆盖率为代价。各臂金标准重算后 beneficial 分母不同，因此跨系统比较限臂内，跨臂只比同系统的相对量。E 臂 B3 因 dev 重新选阈值而不满足相对 B 臂的简单单调剂量关系，未包装成普遍单调结论。

**风险对齐与剂量网格**：B/D 两臂完成 B2/B3/B4/M5/M6 在 unsafe 上限 0/0.02/0.05 的阈值扫描；逐系统点估计、95% CI、阈值、成本与分母登记于 `arm_system_summary.csv`。另完成 ×0.25/×0.5/×1/×2 × declared/OU 的 24 格剂量—响应（B2/B3/M5，每格 8 次真值重复）。该网格固定使用案例声明的 `dispatch_threshold()`、不按压力格重新调参，故用于观察默认策略的剂量响应，不与主臂 dev 选阈值结果逐格等同。

**稿件与提交字段**：`main_v4.tex` 保持 **6 页 / 0 overfull / 0 undefined**；两页 `extended_abstract_v4.tex` 为 **993 词 / 2 页 / 0 overfull**，摘要明确主基准与校准条件，Status and Limits 区分声明金标准与浮标压力分裂。门户短摘要 **1,937/2,250 字符**，修正 B3 为执行时守卫、M6 才对应 0.461 零风险覆盖率的归属。AI 使用披露删除“逐行读过全部代码”“作者亲自核查全部法条”等不可证表述，并准确标明仅两个校验器提供 `--selftest`。

**证据与复现门禁**：`verify_v4_numbers.py` 两稿两表 **0 个未溯源数字**；`check_submission_consistency.py` 通过且反证注入被拒；`verify_drift_split_repro.py` 判定臂 A 全精度逐位复现；`paper_wordcount.py` 通过。两稿 PDF 均为 US Letter、PDF 1.5、字体全嵌入、无 Type 3、无未解析引用；唯一故意保留的占位是第二/第三作者姓名。26 MB 原始 `outcomes.csv` 另存无损 `outcomes.csv.gz`（789 KB），gzip 完整性与解压逐字节一致均通过。

**本轮仍未完成的外部事项**：真实第二/第三作者姓名；E1 被试招募；E3/E4/E5 外部协作；六条款法律解释审查；预注册人工审计研究与两站点现场试验。上述事项均未宣称已执行。

## 十四、独立审阅后的口径与合规收口（第十一轮，2026-11-29）

**风险分母不再混淆**：unsafe-release rate 明确定义为“不安全释放 / 系统结算时仍无效的机会”，不再把它当作 $P(\text{invalid}\mid\text{dispatch})$。新增固定分母伤害密度（每 11,000 个决策的不安全释放数）与放行条件错误率，并由 `scripts/audit_release_metrics.py` 对冻结 outcomes 做按基础事件聚类的 2,000 次 bootstrap。主基准 B2/B3/M5 的 unsafe-release rate 为 0.322896/0.012847/0.004803；条件错误率为 0.549263 [0.484837, 0.616697]/0.028397 [0.015410, 0.044746]/0.011650 [0.005156, 0.020866]。无放行的臂将条件错误率记为未定义，而不是零。

**基线与时序归因纠正**：B1 实际是“引文哈希检查 + 几何概率阈值”，不是检索分数基线；正文、表图与生成脚本统一改称 citation-hash guard，内部冻结标识保持不变。B2/B3 的 dev 阈值分别为 1.0/0.7，因此主对比不再是纯粹的时序差异；正文补报共同 $\tau=0.7$ 的配对结果 0.510/0.013，确认方向并披露阈值混杂。

**零结果与漂流边界降格为准确表述**：M6 的零观测不安全释放点是在测试集包络上选出的 $\tau=0.99$，覆盖率为 0.461，不是经过 dev 验证的可部署零风险配置。六臂中 C 臂 M5 零放行、零覆盖，不能称为有效恢复；OU 参数在同一组 17 条轨迹上拟合并评测，仅属样本内敏感性，不是独立验证。SITL 统一更正为 32 项断言中 31 通过、1 项建议性提示。

**法律与运行边界同步收紧**：六条法条原文已与公布来源逐字匹配，但 MEPL 到法典条号的映射与法律解释仍待领域复核；登记映射不产生清理权限。检测与机器人采集分别有演示，不能写成整套闭环已解决。置信区间只覆盖情景重采样，不覆盖模型形式误差；潮汐、Stokes 漂移、搁浅、天气、船流、通信故障与抓取缠绕风险均未建模。数据可用性改为“项目仓库已归档，公开发布与稳定哈希访问仍待完成”，未在未推送前宣称已公开。

**最终本地门禁（第十一轮当时口径，最新见第十六节）**：全文 7 页、两页摘要 979 词/2 页，均为 US Letter、PDF 1.5、字体嵌入且无 Type 3；无 overfull、无未解析引用。门户短摘要 2248/2250 字符，数字一致性检查及反证通过；论文数字溯源 0 个未溯源；漂流对照臂 66 项复现比较 Δ=0。第二/第三作者姓名等外部阻塞项保持显式未完成。

## 十五、提交前冷审与官方要求复核（第十二轮，2026-11-29）

**官方日期与提交阶段纠正**：Aberdeen 官网确认会期为 2027 年 6 月 21–24 日，摘要提交开放为 2026 年 10 月 1 日、截止为 2027 年 1 月 15 日，作者通知为 2027 年 3 月，终稿截止为 2027 年 5 月 24 日。公开页没有把 1 月 15 日写成全文截止，也没有公布截止时区。2250 字符、500–1000 词、两页扩展摘要、IEEE 模板、ORCID、版权、注册、现场报告与 AI 字段均需登录 EventsAir 后核实；稿件和状态文档已将这些口径标为内部保守假设，而不是 Aberdeen 2027 官方规则。

**风险对照不再过度归因**：“risk-matched / 等风险”统一改为“common unsafe-release ceiling / 共同不安全释放率上限”。结算是系统相关的，不安全机会分母可以不同，因此该对照不是 matched-risk 因果对比；测试集包络最优点仍明确标为不可直接部署的配置上界。表 II 的加粗说明改为分别标出满足上限条件系统中的最低成本和最少干预，表 III 保持标出最佳可行覆盖率，均与实际加粗单元格一致。

**软件、法律和养殖风险边界收紧**：SITL 只验证命令路径与平台集成，不证明采集性能或海试；L4 通过只记录原型中的书面支持，不产生法律权限。限制段补入养殖设施、网缆、养殖生物体和螺旋桨扰动；六条映射仍待法律/领域复核。AI 披露与正文对齐，明确助手未产生数据、测量或引文。

**闸门假成功修复（第十二轮当时口径，最新见第十六节）**：`check_submission_consistency.py` 现在字符超限也返回非零，并用 2251 字符注入自证；`--selftest` 同时执行真实报告。`verify_v4_numbers.py --selftest` 不再丢弃真实核验失败，并动态选择六个出处池中不存在的负探针，避免固定探针撞值。门户短摘要压缩至 **2242/2250 字符、300 词**；两页扩展摘要在补充浮标筛选口径后为 **970 词**，重新编译后仍为 **2 页**。

**最终 PDF 与状态文档**：`main_v4.pdf` 为 **7 页**，`extended_abstract_v4.pdf` 为 **2 页**；两者均为 US Letter、PDF 1.5、字体全嵌入、无 Type 3、无 overfull、无未解析引用，并已逐页渲染检查图表与分页。状态文档删除重复目录并重建为单一 TOC，保存后回读确认 `dirty=false`；TOC 页码域仍需 Word 打开时计算，本环境未做 Word 版面目视验收。保存文件 SHA-256 为 `53a8622f7ac9ac69ec0598da1be2ee2a3f67a5829df25c21cf95dda887fee289`。

**末轮数值与披露冷审**：删除“解析高斯对凸区域保守”的无证据声明，明确其仅为近似且不保证保守上界；`make_paper_tables_v4.py` 统一采用 `ROUND_HALF_UP`，M6 零观测风险点成本由表格 7.09 更正为与正文一致的 7.10（原值 7.095）。浮标口径澄清为全部 22 条轨迹共 4,070 点，实际统计其中至少 60 点的 17 条轨迹、共 3,927 点。B3 的 `evidence_defect` 不安全释放率精确值为 0.0004703669，正文改为 0.00047，不再误写为 0.001 或称两侧都严格为零。AI 披露删除未核实的“系列 CFP 4–10 页合规”断言，表号改为 I–III、实际论文图号改为 1–4。

**仍未完成的外部事项**：真实第二/第三作者信息；登录门户核对字段；E1 被试招募与 432 个判断；E3 独立专家盲标；E4 养殖区踏勘；E5 法律/领域复核；E6/E7 现场感知和硬件研究；公开仓库发布前的全仓密钥与隐私审计。上述事项均未宣称已完成，本轮只授权本地提交，不推送远程。

## 十六、金标准同步重建、缓存身份加固与最终收口（第十三轮，2026-11-29）

**修复陈旧金标准**：发现只改案例上下文会让 `case.gold` 与 `truth_positions` 留在旧参数上，导致敏感性、风险扫描和漂流臂之间口径不一致。`scenarios.py` 新增共享 `rebuild_case_with_context()`，同步重建上下文、金标准和真值位置；粒子真值缓存键纳入动作、证据、审批、执行时刻、区域、真值种子、审批延迟、重观测延迟与 sigma，纯成本变化复用粒子真值但重算 oracle 损失和理想/可接受决策。默认上下文重建在 190 个案例上通过恒等检查。

**检查点与缓存身份**：XL 检查点签名绑定完整案例 dataclass、几何、时间戳、核心实现与条款注册表哈希；风险阈值逐点保存，M5 损失扫描逐格重建金标准。漂流主臂、风险曲线和剂量—响应行均绑定数据、拟合参数、基础规格、重复次数、XL 臂 A 输入和实现哈希；结果缓存同时绑定 gzip CSV 的 SHA-256，所有写入采用临时文件替换。`--risk-only --force` 只刷新风险曲线，保留主臂与剂量网格；签名不匹配的主臂、剂量行和陈旧 CSV 会被拒绝。独立探针覆盖了几何/时间戳/动作目标变更、XL 臂 A 输入变更、缓存失效、原子写入失败保留旧文件，以及 `--risk-only --force` 的隔离语义。

**最终敏感性与 regime 网格**：五个旋钮已用同步金标准完整重算。审批延迟 300→7200 s 时，覆盖率 0.586306→0.371532，成本 5.733636→10.549091；`loss_missed_window=5` 与 7200 s 两个单元格由当前实现逐指标复现，Δ=0。24 格 loss×observation-cost 网格完整重算后与旧产物字节级一致（SHA-256 `27da655da2566ecbb4d37749e7c015fb3d299df19fb88f14531cf877ca84ab1b`），19/24 格触发补观测，最大 `mean_reobserve=0.0363636364`；10 个轴交点与新敏感性结果全部 Δ=0。Figure 5 已按新敏感性产物重绘，正文不使用 Figure 6，因此无需重编 PDF。

**风险包络与比例纠正**：共同 unsafe-release ceiling 0.02 下，B3/M5/M6 覆盖率分别为 0.573/0.563/0.550，成本 7.60/9.74/6.46；0.00 下 M6 为 0.461/7.10，B3/B4/M5 为 0.423/8.44、0.403/11.31、0.329/1.76。B4 的低点估计 unsafe 0.003 对应 68% 决策重观测、20× M5 重观测、4.6× 干预和 1.8× 成本，不能再包装为更优守卫。门户摘要明确 0.549/0.028 是 dev 调参 B2/B3 的放行条件错误率，不是 unsafe-release rate 的分母。

**清单与签名修正**：风险与敏感性 sidecar 清单补齐源码/输出哈希、命令、git 提交和评测签名；修正清单把 32/88 个基础事件误标为 dev/test 案例数的问题，改为同时登记 32/88 基础事件和 160/440 案例。该修正只涉及清单元数据，评测逻辑、输入和输出不变；漂流缓存签名相应迁移为 `b13f491a3dd471463a59b1ef2895f5cf9b48d3648ac39d344e6c6545429bb53e`，129 个缓存、24 行剂量网格、A–F 主臂和汇总的签名及 CSV 哈希全部验证通过，66 项复现比较最大 Δ=0。

**最终门禁与交付物**：数字溯源 0 个未解析 token；门户一致性 2215/2250 字符、295 词；两页扩展摘要 974 词；风险/敏感性自测、反证注入、缓存与原子写入探针通过；证据门控单元测试 34 项全绿。`main_v4.pdf` 7 页、`extended_abstract_v4.pdf` 2 页，均为 US Letter、PDF 1.5、字体全嵌入、无 Type 3、0 overfull、0 undefined，并已逐页渲染检查。状态 DOCX 保存后 `dirty=false`，SHA-256 `ebf217738fe2804bcd350618d20465fe287d9c224c121975bc584cc1720a8977`；38 个 TOC 页码域仍待 Word 打开计算，本环境未做 Word 版面目视验收。

**边界保持不变**：六条款原文匹配不等于法律解释或清理权限；OU 仅为同轨迹样本内敏感性；C 臂零覆盖不是有效恢复；SITL 为 31 通过、1 项建议性提示，不是海试。真实作者信息、E1/E3/E4/E5/E6/E7 与公开仓库审计仍属外部阻塞。本轮只做本地提交，不推送、不上传、不代填作者或外部研究。

## 十七、格式与图表终轮打磨、单作者定稿（第十四轮，2026-12-07）

**这一轮只动排版、图注、表格子集与署名占位，不改任何实测数字或结论。** 此前各节关于“第二/第三作者占位”的描述由本节取代。

**表格对齐与 EA 版面**：`make_paper_tables_v4.py` 的 `stack()` 从垂直居中的 `\shortstack[r]` 改为顶对齐的嵌套 `tabular[t]`，Table II 与 EA Table I 的点估计现在与行标签同基线、CI 在下方；数值逐项未变，生成文件与旧表 diff 仅单元格宏不同。EA 表格新增 `tab_results_ea.tex` 子集（B0–B4、M5、M6），A1–A4 消融改由正文报告，表格与五条参考文献因此收回第 2 页；EA 的 59 个数值 token 均为完整表 token 的子集。主论文 Table II 保持完整消融。

**图件可读性**：Fig. 1（主稿）删除与 DENY 框重复的 “hard violation” 箭头标签，把 “discretion” 左移避开绿色虚线，Fig. 3 的 (a)/(b) 面板标号移入画布、不再裁切，Fig. 4 的 `0.555`/`0.526` 等标注重新排位；Fig. 2 目标标签加白底、星标标签错位排布。主稿图内文字由约 4.3–5.6 pt 提升到约 6.2–8 pt；EA 改用新的简化三联图（`fig1_gate_ea.pdf`，6.0×2.55 in），并把中间出口统一为 “INSUFFICIENT”，与正文三状态一致。

**署名与披露**：两稿移除 `\todo` 与合作者占位，当前均为单作者 **Yongxiang Li**（School of Computing and Information Science, Fuzhou Institute of Technology；Liiiyonx@163.com）；未虚构任何合著者、单位或邮箱。主稿保留完整 AI 披露；EA 增加紧凑的 `AI use.` 段（Qoder 协助代码、图件与文字，未产生数据、测量或引文，作者逐项复算）。EA 现为 **965 词**（内部目标 ≤1000），仍为 2 页。

**最终门禁**：`verify_v4_numbers.py` 0 个未溯源 token；`check_submission_consistency.py` 门户短摘要 **2215/2250 字符、295 词**；`selftest_evidence_gate.py` PASS（越级宣称被捕获、带来源宣称豁免、退出码语义正确）；`verify_drift_split_repro.py` 臂 A 逐位复现、最大残差 0。两份 PDF 均 US Letter 612×792、PDF 1.5、字体全部嵌入、无 Type 3、0 overfull、0 undefined、0 raster image；主稿 7 页、EA 2 页，已逐页渲染目检。旧主稿 PDF 因被查看器占用，先保留为 `main_v4_prev_20261207.pdf`，再写入新 `main_v4.pdf`。

**边界不变**：真实合作者信息、E1/E3/E4/E5/E6/E7、门户字段与 2027 官方规则仍属外部阻塞；六条款仅原文匹配，法律解释与清理权限仍待领域复核；OU 为同轨迹样本内敏感性；C 臂零覆盖不是有效恢复；SITL 31 通过 + 1 建议，不是海试。本轮只做本地生成与本地提交，未 push、未上传、未提交门户。
