# 公开漂浮垃圾基准感知评测（SC-FloatWaste）

> 版本：1.0 ｜ 编制日期：2026-10-08
> 用途：**感知精度对外口径的唯一事实源**。所有材料引用精度数字必须回到本文。
> 上位纪律：`项目文档/探海灵眸_治理智能体叙事基线.md` §5、计划书 §1 证据分级。

---

## 0. 一句话结论

**感知精度不再只有 `not_evaluated`。** 神经网络检测通道已在**第三方公开漂浮垃圾基准
SC-FloatWaste** 的**官方 `val` 划分独立测试集（400 张 / 1,490 个真值框 / 三区域）**上
跑出可复现的真实数字；**连江本地**的独立测试集仍为空，OpenCV 通道对静态图不适用，
因此本地现场精度依然不可报告。

> ★★ **本页所有数字都是「第三方公开数据集上的独立评测精度」**，
> **不是连江现场验证，也不是本项目设备的实测精度。**
> 禁止写成「现场验证」「真实海域验证」「本项目设备实测精度」。

---

## 1. 为什么需要这个评测

三个真实缺口推动：

1. 评委必问「准确率多少」，而原口径只有 `not_evaluated` —— 一个数字都没有，等于放弃这一栏；
2. OpenCV 通道**依赖连续帧建背景模型**，在单张图测试集上不适用，无法用它的指标回答"检测准不准"；
3. 开放词汇通道（亮点②）**在项目自己的数据上完全没有量化证据**，只有定性对照。

**为什么不直接用连江数据**：连江养殖区的真实影像尚未采集（见计划书 §4 缺口），
在数据到手之前，公开基准是**唯一可以立刻拿出的、可复现的量化证据**。

---

## 2. 数据集与隔离设计

### 2.1 数据来源

| 项 | 内容 |
| --- | --- |
| 名称 | **SC-FloatWaste / FloatWaste** —— 多区域河流漂浮垃圾检测基准 |
| 规模 | 7,906 张标注图 / 27,583 个框 / 25 个细类 / 3 个区域 |
| 区域 | Indonesia（Citarum 流域）、Australia NSW（悉尼）、Australia Tasmania（Hobart） |
| 标注 | COCO detection（`bbox`，无 mask） |
| 许可 | **CC BY 4.0** |
| 获取 | HuggingFace `OliviaWuYJ/sc-floatwaste`；Zenodo DOI **10.5281/zenodo.21934286**（可引用版本） |
| 官方划分 | train 7,110 / val 796，**官方声明两者不相交** |

### 2.2 本项目如何使用（隔离规则，冻结）

| 分集 | 来源 | 数量 | 用途 |
| --- | --- | ---: | --- |
| `test`（独立测试集） | 官方 **val** 划分 | **400** | 只做最终评测，**永不参与训练/调参** |
| `train` | 官方 **train** 划分（Indonesia） | 600 | YOLO11 微调 |
| `val` | 官方 **train** 划分（Indonesia 余量） | 172 | 训练期选择/早停 |

**区域构成（test）**：Indonesia 90 / NSW 164 / Hobart 146。

**★ 隔离靠的是数据集发布方的官方划分，不靠本仓库随机切分。**
「训练没见过测试图」由官方 train/val 不相交保证；本构建器**不做任何随机切分**
（随机切分只会破坏官方隔离，还会把同一段视频的相邻帧分到两边）。
选取规则是区域内按 `file_name` 升序的**确定性**取样，无随机种子。

清单：`ml/datasets/manifests_public/{test,train,val}_floatwaste_2024.yaml`。

### 2.3 构建与可复现

```powershell
# 1) 读标注（COCO）
#    需先取 instances_val.json / instances_train.json 到 D:\seahawk-work\floatwaste\
# 2) 按冻结配额下载并落盘 + 生成 PROVENANCE.json
python scripts/fetch_public_floatwaste.py --plan
python scripts/fetch_public_floatwaste.py --download --workers 6
# 3) 校验所有落盘文件都是真图片（防止把 HTTP 错误页当图片存档）
python scripts/fetch_public_floatwaste.py --verify
```

`PROVENANCE.json` 记录：源标注 SHA256、选取规则、四类映射表、许可与 `claim_boundary`。

### 2.4 标签空间

公开基准是**单类 `litter`**。本评测以单类为主口径（回答"有没有找到漂浮垃圾"）。
另有 `labels_contract4/` 把 25 个细类按**本项目自行定义的近似映射**并入
`foam / plastic / fishing_gear / other` 四契约类 —— **那是我们的定义，不是数据集官方标注**，
对外必须标注该边界。

---

## 3. 评测通道与配置

| 通道 | 模型/权重 | 是否训练过本数据 | 代码路径 |
| --- | --- | --- | --- |
| `world` 开放词汇零样本 | `yolov8s-worldv2.pt`（YOLO-World） | **否**（零样本） | `edge/detector/world_detector.py` |
| `yolo11` 有监督微调 | `yolo11s.pt` → 本文 2.2 的 train 分集微调 | 是（仅官方 train 划分） | `ml/scripts/evaluate_public_litter.py` |

**★ `world` 通道直接调用产品里那条 `WorldDetector`**，不是另写一份推理 ——
"评测的模型"与"演示现场加词的模型"是同一个类、同一份权重（哈希见指标 JSON）。

**指标定义**：IoU 0.5 贪心匹配；AP 用全点插值（VOC2010+/COCO 风格单调包络）；
`mAP50-95` 为 IoU 0.50–0.95（步长 0.05）十档 AP 的均值；另报 best-F1 工作点与固定门限下的 P/R/F1。
AP 需要完整 PR 曲线，故**模型侧打分下限压到 0.001**（这不是产品运行门限，见 §5）。

---

## 4. 结果

> **2026-11-22 交付口径**：当前随包交付物是 `ml/models/best.onnx`
> （seed0、imgsz=640、FP32、严格单类 `litter`），其独立测试集结果为
> mAP@0.5 **0.4782**、mAP@0.5:0.95 **0.2995**、best-F1 **0.5174**
> （best-F1 conf 0.4486）；分区域 mAP@0.5 为 Indonesia 0.5803、
> Hobart 0.5515、NSW 0.3264。报告见
> `artifacts/metrics/public_floatwaste_yolo11_onnx640_seed0_best.json`，
> 契约见 `ml/models/model_manifest.json`，真实 Runtime 验收见
> `artifacts/model-validation/acceptance-summary.json`。
> 下文的 PyTorch 1280 单运行和三种子汇总属于研究记录，不是当前 ONNX 交付指标。

> **2026-11-20 更新（3 种子重复，论文 v3 口径）**：下文 §4.1/§4.2 的 `yolo11` 微调
> 单运行数字（0.5135 / 0.3444 / 0.5376；分区域 0.7229 / 0.3341 / 0.4029）为
> **历史单运行口径，已被 3 种子重复取代**。现口径：seeds 0/1/2 × 60 epochs
> （当前栈 torch 2.9.1+cu128 / ultralytics 8.4.115），test 评测统一原口径
> `--conf 0.001 --max-det 300`（runner 首遍漏 `--max-det`，默认 100 截断检测，
> 已用 `scripts/eval_seed_repeats_maxdet300.sh` 纠正重跑）。early-stopping
> checkpoint 3-seed mean±std：mAP@0.5 **0.4913±0.0121**、mAP@0.5:0.95
> **0.3276±0.0171**、best-F1 **0.5281±0.0160**；分区域 mAP@0.5 均值：
> Indonesia 0.6896±0.0237、NSW 0.3491±0.0434、Hobart 0.4256±0.0357。
> **单运行"训得更久牺牲跨域"的发现跨种子不成立**：last−best 在 9 个
> 种子×区域组合中 8 个为正（唯一例外 NSW seed2 −0.0327），属种子噪声级差异。
> 汇总产物 `artifacts/metrics/seed_repeat_summary.json`；论文 Table V 与 §VI
> 已同步，零样本通道冻结不动。

### 4.1 历史 PyTorch 1280 单运行结果（研究记录，非当前交付指标）

| 通道 | 配置 | mAP@0.5 | mAP@0.5:0.95 | best-F1 | 检测数 |
| --- | --- | ---: | ---: | ---: | ---: |
| `world` 零样本 | 出货词表，imgsz=960 | **0.1432** | 0.0930 | 0.2702 | 5,294 |
| `world` 零样本 | 出货词表，imgsz=1280 | 0.1155 | 0.0744 | 0.2417 | 8,495 |
| `yolo11` 微调 | 官方 train 划分子集训练 60 轮，imgsz=1280 | **0.5135** | **0.3444** | **0.5376** | 44,058 |

**一句话读法**：有监督微调的 YOLO11s 把 mAP@0.5 从零样本的 **0.1432 提到 0.5135（3.6×）**，
best-F1 从 0.2702 提到 0.5376（P 0.5665 / R 0.5114 @ conf 0.5276）。
**这就是"为什么既要有开放词汇通道、又要有可训练通道"的量化答案。**

**微调通道的训练与选型口径（必须写明，否则数字不可信）**：
- 训练集 600 张（官方 train 划分的 Indonesia），验证集 172 张，**测试集从未参与训练或调参**；
- 权重按**验证集 mAP@0.5 最优**选择（第 48 轮，val mAP50 = 0.3839），**不是按测试集挑的**；
- 60 轮全部跑完，训练耗时 32.6 分钟（RTX 5060 Laptop，imgsz=1280 / batch=4 / AdamW）。

**零样本出货词表**（来自 `label_map.DEMO_DEFAULT_CLASSES`，**依据本基准之前就已冻结在代码里**，
未针对本测试集调过词）：
`plastic bottle` / `plastic waste` / `garbage` / `fishing net` / `foam debris` /
`marine debris` / `discarded shoe`

> **一个反直觉但真实的结果**：把输入分辨率从 960 提到 1280，零样本 AP **反而下降**
> （0.1432 → 0.1155）。原因是更高分辨率下模型在低置信度区产生更多假阳（检测数 5,294 → 8,495），
> 拉低全点插值 AP。**这条本身就值得在答辩里讲**：它说明"把图放大"不等于"更准"，
> 而门限与工作点必须按通道分别标定。
>
> **口径说明**：两种通道都用 `--conf 0.001` 的极低模型侧下限（AP 需要完整 PR 曲线），
> `--max-det 300`。这个 0.001 **不是**产品运行门限（产品侧开放词汇通道默认 0.02，见 §5 第 6 条）。

### 4.2 历史 PyTorch 1280 分区域结果（研究记录）

数据集 README 明确要求"分区域报告，不要只报汇总"。
**训练集只来自 Indonesia**（官方 train 划分），因此 NSW 与 Hobart 是**完全跨域**测试：

| 区域 | 图像 | 真值框 | 每图框数 | 零样本 mAP@0.5<br>（imgsz=960） | YOLO11 微调 mAP@0.5<br>（imgsz=1280，60 轮） | 是否训练域 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Indonesia（Citarum 流域） | 90 | 850 | 9.44 | 0.1299 | **0.7229** | ✅ 是 |
| NSW（悉尼） | 164 | 204 | 1.24 | 0.2105 | **0.3341** | ❌ 跨域 |
| Hobart（塔斯马尼亚） | 146 | 436 | 2.99 | 0.2408 | **0.4029** | ❌ 跨域 |
| **汇总** | 400 | 1,490 | 3.73 | 0.1432 | **0.5135** | — |

**三个必须讲出来的结论**：

1. **同域精度大幅提升**：Indonesia（训练域）0.7229 —— 在每图 9.44 个框的高密度小目标场景下，
   这个数字说明"目标小 + 密度高"并非不可解。
2. **跨域泛化成立但不免费**：只见过印尼河道的模型，在澳大利亚两类水域上为 **0.33–0.40 mAP@0.5**。
   ★ **一个诚实的负面发现**：训练到第 14 轮时（未训完）跨域 NSW 是 0.4431、印尼是 0.6271；
   训满 60 轮后印尼升到 0.7229，**但 NSW 降到 0.3341** ——
   **继续训练提升了同域精度、牺牲了一部分跨域泛化**。
   这说明"域适配"要靠**多区域训练数据**，不能靠延长训练。
   （这也解释了为什么现场数据必须自己采，而不是拿公开基准刷分。）
3. **两条通道方向一致**：零样本在三个区域都低于微调（0.13–0.24 vs 0.33–0.72），没有"某一区域反常"的隐患。

### 4.2b 零样本通道的分区域检测量（解释为什么 AP 低）

| 区域 | 真值框 | 零样本检测数 | 每图检测数 |
| --- | ---: | ---: | ---: |
| Hobart | 436 | 3,487 | 23.9 |
| NSW | 204 | 1,218 | 7.4 |
| Indonesia | 850 | 589 | 6.5 |

Indonesia 真值最多（850）但零样本检测最少（589）—— **漏检是零样本通道的主要失效模式**，
而不是乱报。这与 §4.3 的"高门限下 precision 0.5、recall 2%~6%"完全一致。

### 4.3 置信度工作点（零样本，imgsz=960，单类汇总）

| 门限 | Precision | Recall | F1 | TP / FP / FN |
| ---: | ---: | ---: | ---: | --- |
| 0.05 | 0.5054 | 0.0631 | 0.1122 | 94 / 92 / 1,396 |
| 0.10 | 0.5065 | 0.0262 | 0.0498 | 39 / 38 / 1,451 |
| 0.25 | 0.3750 | 0.0040 | 0.0080 | 6 / 10 / 1,484 |
| best-F1（≈0.0063） | 0.2898 | 0.2530 | **0.2702** | 377 / 924 / 1,113 |

**读法**：零样本通道**精度尚可、召回很低** —— 在高门限下 precision 能到 0.5，
但召回只有 2%~6%。这与"开放词汇模型在域外数据上偏保守"一致，
也解释了为什么产品线把它定位为**"现场加词"的补充通道**，而不是主告警链路。

### 4.4 指标文件

| 文件 | 内容 |
| --- | --- |
| `artifacts/metrics/public_floatwaste_yolo11_onnx640_seed0_best.json` | 当前交付 ONNX 640 指标（唯一可对应当前 `best.onnx`） |
| `artifacts/metrics/public_floatwaste_world_test_imgsz960.json` | 零样本 960（主结果） |
| `artifacts/metrics/public_floatwaste_world_test_imgsz1280.json` | 零样本 1280（分辨率敏感性） |
| `artifacts/metrics/public_floatwaste_yolo11_test_seed0_best.json` | 历史 PyTorch 1280 单运行，不得当成当前 ONNX 指标 |

每个 JSON 都含：命令、日期、样本量与分母、逐类与逐区域指标、权重 SHA256、
清单路径、`claim_boundary`，以及 `not_evaluated` 原因的显式记录。

### 4.5 复现命令

```powershell
$env:PYTHONIOENCODING='utf-8'
$PY = "C:\Users\Liii\AppData\Local\Programs\Python\Python310\python.exe"   # 已装 torch+cu128 / ultralytics

# 零样本通道（产品同一条代码路径）
& $PY ml\scripts\evaluate_public_litter.py --manifest-dir ml\datasets\manifests_public `
    --split test --channel world --imgsz 960 --device 0 --label-space litter `
    --output artifacts\metrics\public_floatwaste_world_test_imgsz960.json

# YOLO11 微调通道
& $PY ml\scripts\evaluate_public_litter.py --manifest-dir ml\datasets\manifests_public `
    --split test --channel yolo11 --weights D:\seahawk-work\runs\floatwaste_yolo11s\weights\best.pt `
    --imgsz 1280 --device 0 --label-space litter `
    --output artifacts\metrics\public_floatwaste_yolo11_test.json
```

---

## 5. 口径边界（红线，逐条不得违反）

1. **第三方公开数据**：非连江海域、非本项目设备。只能写
   「在公开漂浮垃圾基准独立测试集上的精度」；**禁止**「连江现场验证」「真实海域验证」
   「本项目设备实测精度」。
2. 清单里的 `evidence_level: E3` 指的是**底层影像为真实场景数据**（`data_type: real` 的冻结映射），
   **不是**「本项目已完成现场验证」。登记表 `R-PC-01` 记 **E2**（本评测是软件评测报告）。
3. **不得把 YOLO-World 的 LVIS 35.4 AP / YOLOE 35.9 AP 说成本项目成绩** —— 那是论文在
   LVIS 基准上的数字，与本基准数字必须分开两栏。
4. `76%` 仍是**时序链路误报抑制率**，与本页任何数字无关，**禁止混用**。
5. 单类 `litter` 指标与四契约类分组指标**必须分开写**；四类分组是本项目的近似映射。
6. **可复现性即生命线**：交付答辩前必须能现场复跑评测脚本；不能复跑的数字不得写进材料。
7. **本次数字不构成对连江现场的承诺**；现场精度需在连江采集独立测试集后另行评测。

---

## 6. 已知局限（主动讲，不要等评委问）

1. **训练集只有 600 张、且只来自 Indonesia**：NSW/Hobart 属跨域，模型没见过该域；
   分区域报告就是为了不掩盖这一点。**而且延长训练会让跨域指标变差（见 §4.2）**，
   说明补数据的优先级高于调参。
   ★ **训练过程的真实现场**：第一轮训练到第 15 轮时因**宿主内存不足**
   （DataLoader 4 worker × 4K 图像，OpenCV `Insufficient memory`）中断；
   把 worker 降到 2 并 `resume=True` 续训后跑完全部 60 轮。这条如实记录，
   也说明**边缘/训练环境的内存预算同样是工程约束**。
2. **零样本召回很低**（best-F1 工作点召回 0.25）：域外数据上的固有局限，产品定位已如实说明。
3. **公开基准与连江场景仍有分布差异**：基准是河流/城市水道，连江是海水养殖区，
   垃圾构成（EPS 泡沫浮球为主）与光照/水面条件不同。**这正是必须补连江数据的原因。**
4. **未做多尺度测试（TTA）与模型集成**：本评测是"出货配置"的单次前向，不做刷分。
5. **四契约类分组指标是近似映射**，不作为主口径。
6. **两种通道的 `--conf 0.001` 是为算 AP 压出来的下限**，不是产品运行门限；
   引用 P/R 时必须同时说明该门限，否则数字会被误读。
7. **测试集只用于报告，未用于任何超参/门限/词表选择**：模型选择完全在 `val` 分集上完成
   （按 val mAP@0.5 取第 48 轮）。这一点是数字可信的前提，不得违反。

---

## 7. 下一步

| # | 事项 | 依赖 |
| --- | --- | --- |
| 1 | 连江岸基点位采集 → 标注 → 建立**本地**独立测试集（这才是 E3 现场精度） | 用户实地 |
| 2 | 用本地数据评测并替换本轮公开基准数字为"现场精度" | 上一条 |
| 3 | 在 `val` 分集上做词表/分辨率选择，再回测 test（本轮**未**在 test 上调参） | 助手 |
| 4 | 补真多跳检索的可复现实例（当前 R-KN-04 是 `hop_count=0` 直接引用） | 助手 |
| 5 | 把本页主结果同步进 README / 计划书 / PPT 精度页 / 答辩手册 | 助手 |
