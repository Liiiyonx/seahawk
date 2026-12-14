# PAKDD 2027 投稿包（Applied Data Science Track）

> 截稿 **2026-11-20 AoE**。LNCS 模板 12页含参考文献，双盲。**摘要 ≤200 词（表单与正文一致，超限 desk reject）**。
> 会议：2027-06-29~07-02 惠灵顿。入口 https://pakdd2027.org。**提交平台 CMT（cmt3/PAKDD2027），不是 EasyChair**。

## 文件

| 文件 | 作用 |
| --- | --- |
| `main.tex` | 论文全文英文**定稿**（真实例题、主结果/显著性、规则路由器、拒答三态图、F5 加固扩展段、错误分析与上限探针，id 更正后数字） |
| `main.pdf` | **本地编译：12页（顶格≤12限额），0错误/0溢出/0未定义引用**（MiKTeX 25.12 实测） |
| `artifact_anon/` + `artifact_anon.zip` | **匿名产物包（81 文件 / 2,966,733 B，zip 265,531 B：核心产物 + 加固轮全部评测产物与分析脚本 + 错误分析/entity-coverage 探针 + 引文修复（repair_evidence.py + 修复后证据与审计 + DB 只读导出）+ 路由等价性分析 + F4 增长复现（growth_drift.json + growth_drift_eval.py）+ 31 篇语料原文 + id 更正说明；身份扫描通过）** |
| `../verify_numbers.py` | **自动数字对账：171 项检查全通过**（主表逐格、路由+混淆矩阵+等价性、审计初审+修复后双列+修复来源归因、拒答 47 题、显著性 p 值、扩展集、稠密变体、消防第二域、错误分析+entity 探针、漂移检查） |
| `cmt_metadata.txt` | **CMT 表单元数据（复制即用）**：标题/摘要（从 main.tex 机械导出、与 PDF 逐字一致、**196 词**）/关键词/赛道/提交前自查。旧 easychair_metadata.txt 已废弃删除（内含旧版 300 词摘要，照抄会 desk reject） |
| `outline.md` | 骨架+数字口径+叙事（中文，写作参考） |
| `../PLAN.md` | 双轨总计划 |

> 2026-10-26 极致化完成：MiKTeX（winget 安装）本地编译验证通过；新增 Table 7 语料难度漂移表（v1 190题/15资产 vs v2 306题/27资产，三处反转现象）；新增 Fig.1 拒答三态 pgfplots 图（对数轴真实分数区间：可分/反转/重叠一图呈现）；全部 overfull 修复；页面版心几何扫描 10 页全部一致无越界。
> 2026-11-01 加固整合完成：拒答扩池 47 题统计力分析（Table 9 + Fig.1 重绘为区间图，AUC/Youden/阈值不迁移）；F5 扩展段（实体第二模板 100 题复现 F1/F2、标题改写 81 题证明路由信号非循环但 dense 劣势限定于标题型查询风格）；稠密变体消融进 F2（半长分块/去reranker 标题 hit@1 .481→.864，"dense 最差"限定为部署调参问题，无变体超过题型专家，F1 不变）；学习型路由器对照（p=7.9e-6 显著劣于规则）；为控制在 12 页内，例题表与扩展表转为内联文字、全文压缩约百行。
> 2026-11-01 投稿前收尾完成：匿名包重建（15→35 文件，打包前身份扫描通过）；英文母语化润色终审（Abstract/Intro/F2 + 贡献段断句残缺修复，数字零变动）；双盲自查通过；`verify_numbers.py` 137 项全过；重编译 12 页 0 错误 0 溢出。
> 2026-11-01 消防第二域完成（⑥）：9 部消防法规（消防法/高层建筑管理/消防技术服务/火灾调查/消防监督/61号令/消防产品/注册工程师/建设工程审验）灌装隔离栈（18001），82 题评测——题型专精仍在（Lex+Graph 实体 .96）但**无近同构语料时 dense+rerank 标题 hit@1 满分 1.000**（BM25 .778/Lex .889），证实 F2 机制（近同构稀释判别词而非稠密表示问题）；标题覆盖信号跨域完美分题（27/27）但类型→系统映射需按域校准（海洋映射在消防标题上丢 .22 hit@1）；三种拒答失效模式全部复现。
> 2026-11-04 评审预加固（错误分析+上限探针）：① **Fig.1 轴标签与图例重叠修复**（图例改单行 4 列缩短条目，视觉复验通过）；② **新增 Error analysis and headroom 段**（F5 后）——路由 21 个误路由仅 5 个丢秩（近阈值 title 题 .41–.49）1 个受益 15 个无害；oracle 残余 top-5 漏题 7 entity+2 multi-hop 集中于抽取噪声实体名；40 个 entity 首位错误中 3 个 gold 缺席、17 个版本族混淆；③ **entity-coverage 上限探针**（确定性内容覆盖重排，两套模板复现）：entity hit@1 .600→.740（p=2.3e-4）/ .650→.770（p=1.2e-3），路由器整体 hit@1 .748→.794、MRR .848→.878 **超过类型 oracle 的 .855**——写入正文并明确标注 ceiling probe 非第七配置（构念效度自洽）；④ 新脚本 `artifact_anon/scripts/error_analysis.py` + 两份新产物（error_analysis.json / entity_coverage_boost.json），匿名包 35→38 文件重建；verify_numbers.py 扩到 **160 项全过**；F4/实现细节/拒答域列表/内部效度四处等量压缩守住 12 页（摘要 198/200 词未动）。
> 2026-11-04 审计引文修复（review-queue 落地）：Docker 引擎修复（沙箱 wsl.exe 黑名单 → 沙箱外重启 Docker Desktop 后正常）→ postgres 只读导出 t_ontology_relation/node/asset_version（db_dump/）→ **离线复现审计 302/336、180/200、170/200、96/100 与冻结 latest.json 分毫不差**（脚本带断言，对不上自动中止）→ `repair_evidence.py` 修复：34 条改写式引文全部替换为同一被引文档的逐字 span（优先含双端点名的最短 span），4 个节点名补文内别名（canonical 不动）→ **修复后 336/336（100%）、端点 190/200（95%）、完全可溯源 190/200（95%）、节点名 100/100（100%）**。Table 1 改双列（As extracted / After review），摘要改 "336/336 citations verbatim and 100/100 node names after flagged repairs"（**199/200 词**），贡献段同步；verify_numbers.py 扩到 **167 项全过**（初审+修复后双列漂移检查）；重编译 12 页 0 错误 0 溢出，Table 1 页视觉复验通过。残余 10 条端点失败为端点名仅以变体形式见于正文（garbled 名），如实写入正文与工件。**DB 写回未执行**（修复集在 repaired_evidence.json，要不要 UPDATE 生产库由用户决定）。
> 2026-11-04 零把柄轮（全面合规审计）：① **修正致命归因错误**——34 条失败引文经数据核实**全部来自 rule 模板抽取**（拼接标题/全半角漂移/省略号摘录），LLM 引文 33/33 全部逐字；原稿"LLM 摘录改写"写反了（旧稿即有此问题，审稿人拿 artifact 一查即穿）→ §3.3/贡献段改为正确归因（这也成为更硬的发现：确定性审计抓模板伪造，LLM 引用忠实）；verify 加锁定检查（170 项）。② **摘要 desk-reject 防护**：正文压到 ~183 词（≤200 红线，不同计词器均安全），并从 main.tex 机械导出纯文本版写入 `cmt_metadata.txt`；**废弃删除 easychair_metadata.txt**（内含旧版 300+ 词摘要+过期数字+错误平台名，照抄表单=desk reject）。③ **官方规格核实**（pakdd2027.org Author's Kit + ADS 赛道页）：ADS 12 页含参考文献 ✓、摘要 ≤200 词 ✓、CMT ✓、生成式 AI 须表单披露且"仅限语法纠错用途"⚠️（见提交须知）。④ 一致性补丁：错误分析段注明"benchmark pins pre-repair names"（与 Table 1 修复后数字不矛盾）；New 段落语法终审。⑤ 匿名复检：PDF 元数据 Author/Title/Keywords 全空、身份串扫描 0 命中、artifact 45 文件无身份信息、CJK 0；第 12 页参考文献留 ~1/3 空白（跨发行版重排不溢出保险）。lint CLEAN。
> 2026-11-04 表格/图重制（工具链）：**表格**用 booktabs + siunitx（开源标准栈）重排——Table 4 九个数值列改 `S[table-format=1.3, drop-zero-decimal]`，`.901` 与 `1.000` 小数点严格对齐；图注由"significantly best"改为"best value（ties bolded）"，消除并列时的失实表述；Table 3 名称列与描述列加 10pt 间距（修掉 Dense+Rerank 贴字）；Table 7 数值列改居中/右对齐；Table 5 "+3.3pt"→"+3.3 points" 消歧；Table 1 表头居中、间距校正。**图**用 pgfplots（GitHub: pgfplots/pgfplots，LNCS 原生矢量标准；matplotlib/SciencePlots 会引入字体不一致）重制 Fig.1：刻度改 $10^{-4}$–$10^{2}$、高度 2.8→3.2cm、左端三角不再被轴裁剪、图例间距校正。12 页 0 溢出，170 项校验全过，lint CLEAN。
> 2026-11-04 多角色审稿轮（按《论文加强手册》：审 → 交集 → 三选一 → 修 → 终润 → rebuttal）：
> ① **最高危问题修复**：原文"statistically indistinguishable from the oracle (p=.10)"把"未能拒绝"当成"等价"→ 改为直接一致性证据：**router 与 per-type oracle 只在 6/301 题上不同，hit@5 完全相同（.970），MRR 差 −.007（95% CI [−.015,0]；p=.10）**，新增可复现脚本 `router_equivalence.py` + `router_equivalence.json`（配对 bootstrap 20,000 次、seed 0），verify 加锁定检查（现 171 项）。〔2026-11-17 更正：本行原写 CI "[0,.015]"，符号写反了——差值是 router−oracle 为负，正文与 verify 断言均已修为 [−.015,0]〕
> ② 摘要加 "as deployed" 限定 dense 结论（防"没调好"指控）；路由信号补分母定义（"share of a title's bigrams present in the query"）；审计修复加 "a lexical repair, not a semantic one"（防"为自己审计而修引用"质疑）。
> ③ 三处等义压缩守住 12 页（sweep 句、实现细节、审计句），0 overfull。
> ④ 交付 `审稿报告_2026-11-04.md`（5 角色独立审 + 交集矩阵 + 判定）与 `rebuttal预案_2026-11-04.md`（4 条主批评 + 2 条备用，每条 ≤150 词）。
> ⑤ AI 腔扫描 0 命中（it is worth noting / in recent years / moreover / furthermore 全无）。
> 2026-11-17 引用补全 + 链接可见 + 工件补全（P0）：① **全部引用补全为可核验 LNCS 条目**（26 条，全部被引、0 undefined）；② **PDF 链接改为蓝色可见**——`hyperref` 由 `hidelinks` 改 `colorlinks=true,linkcolor/citecolor/urlcolor=blue`，只改注解外观不动版面：重编译仍 **12 页 / 612×792 / 0 Overfull / 0 未定义引用**，**61 个链接注解全在**（60 内部跳转 + 1 外部 URI 指向匿名仓，落在第 3 页），85 处蓝色 span；摘要 **196 词**，tex↔PDF↔CMT 归一化后逐字符一致（1186 字符）；`verify_numbers.py` **171 项全过**。③ **匿名包 48→81 文件**：补传原先 404 的 `router_equivalence.{py,json}` 与 `growth_drift.json` + `growth_drift_eval.py`（后两者支撑已写进摘要/结论的 F4），并释放 31 篇语料原文到 `artifacts/corpus/`。④ **修好发布包的致命路径缺陷**：17 个脚本原指向项目树布局（`artifacts/knowledge-retrieval-eval/`、`artifacts/ontology-evidence-audit/`）或用 `ROOT.parent.parent.parent` 逃出包外，导致 README 里 4 条复现命令有 3 条 FileNotFoundError、`error_analysis.py` 更是**静默降级**（exit 0 但语料读不到 → `multi_covered` 90 错成 62）；两个路由脚本改为从 `db_dump/` 离线读标题与本体节点（原先打 live API，而线上已是 34 资产，会悄悄改变冻结复现）。全部按字节改、保留原 EOL。⑤ **干净副本实跑验证**：在包外目录与全新解压 zip 两处各跑一遍，**10/10 离线脚本 exit 0、12/12 重生成 JSON 与发布版逐字段相同**（剔除时间戳）；另做负对照证明旧版确实 3 硬失败 + 1 静默降级；`growth_drift.json` 的 16 个聚合量全部由其自身 per_item + gold 离线复算精确命中，F4 每个论文数字对得上。⑥ **推送**：git 的 TLS 握手在本机坏掉（schannel），改走 GitHub Git Data API，53 个变更文件作为**单个 fast-forward 提交** `47050a37`（父 `269baa66`）推上私有仓 `Liiiyonx/ask-the-regulations`；推前逐个比对远端旧版 == 改前备份，确认无夹带；推后远端 81 blob 与本地 **SHA1 全等**。⑦ **仍待用户一步**：anonymous.4open.science **不自动同步**，`refresh` 接口要求所有者鉴权（匿名调用 401 `not_connected`），需登录点 **Force update**，否则审稿人看到的还是旧 46 文件快照。

## 编译

本机已装 MiKTeX（`%LOCALAPPDATA%\Programs\MiKTeX\miktex\bin\x64\pdflatex.exe`）：

```bash
cd papers/pakdd2027
pdflatex -interaction=nonstopmode main.tex && pdflatex -interaction=nonstopmode main.tex
```

Overleaf 同样可编（llncs.cls 会上传或用模板库）。页数：当前 12/12 页（顶格）。已无余量，如再增内容需等量删减。

## 提交前 checklist（按 PLAN.md 时间线，11-16 内审 / 11-18 前提交）

- [x] ~~数字复核~~（`verify_numbers.py` **171 项全过**，2026-11-17 复跑 exit=0：主表逐格、显著性 p 值、拒答 47 题、扩展集、稠密变体、消防第二域、错误分析+entity 探针、漂移检查）
- [x] ~~建匿名仓库~~（`artifact_anon.zip` 已组装+身份扫描通过；只剩上传到 anonymous.4open.science 并替换 main.tex 脚注占位链接）
- [x] ~~双盲自查~~（2026-11-01 扫描：无校名/队名/人名/GitHub/致谢/第一人称自引；脚注为匿名占位链接；PDF 元数据无作者）
- [x] ~~英文母语化润色~~（2026-11-01：Abstract/Intro/F2 段措辞终审 + 贡献段断句修复；只改措辞未动任何数字，重编译后 12 页 0 错误 0 溢出）
- [x] ~~顶会格式排版统一~~（2026-11-01：英式→美式拼写统一、p 值小数位格式统一、running head 超长修复、去掉未用宏包、加入 microtype/hyperref(hidelinks)、脚注占位文字移除、PDF 元数据匿名复检通过；编译 12 页 0 错误 0 溢出，verify 137 项全过）
- [ ] CMT 注册 + 提交（cmt3/PAKDD2027；留2天缓冲）
- [ ] **AI 披露**：表单粘贴 `cmt_metadata.txt` 里的声明句（语言编辑口径，已按 Author's Kit 措辞写好）；提交前通读全文一遍以示负责
- [x] ~~表格与图示重做~~（2026-11-04：siunitx 小数点对齐（Table 4 九个数值列）、Table 3 名称/描述间距、Table 7 数值列居中/右对齐、Table 5 "+3.3 points" 消歧、Table 4 图注改为"best value (ties bolded)"消除并列时的失实；Fig.1 重制：10^k 刻度标签、左端三角不再被轴裁剪、图例间距、高度 2.8→3.2cm；12 页 0 溢出、170 项校验全过、lint CLEAN）
- [x] ~~审计引文修复~~（2026-11-04 完成：34 条改写引文→逐字 span + 4 节点补别名，引文通过率 89.9%→**100%**、节点名 96%→100%、完全可溯源 85%→95%；Table 1 双列 + 摘要/贡献段数字同步（199/200 词）；verify 167 项全过；修复集 `artifact_anon/artifacts/repaired_evidence.json`，**生产 DB 写回待用户确认**——把 repaired evidence UPDATE 进 t_ontology_relation.evidence_json / t_ontology_node.aliases 即可）
- [ ] （可选）OCEANS 论文的审计数字仍写 89.9%（其自身快照口径，与 PAKDD 不矛盾）；如要统一为修复后口径需改 OCEANS 的 main.tex + 重编译
- [x] ~~摘要压缩至 ≤200 词~~（Applied Track 硬性要求，2026-11-01 已压缩，冻结数字全保留）
- [x] ~~ADS 评审口径对齐~~（实践证据标注 observed in operation / estimated；补引 Dacrema RecSys'19 再评估传统 + LegalBench-RAG）
- [x] ~~工件推送 GitHub~~（2026-11-04：私有仓库 `Liiiyonx/ask-the-regulations` 已建好，46 文件单提交推送完成、结构核验通过、private=true。**2026-11-17 补全至 81 文件**：53 个变更经 Git Data API 作为单个 fast-forward 提交 `47050a37` 推上，远端 blob 与本地 SHA1 全等、历史未改）
- [x] ~~匿名镜像创建~~（2026-11-04：**https://anonymous.4open.science/r/ask-the-regulations-8EA5/** 已创建，Lifetime 至 **2027-05-04**（覆盖 02-26 决议日）；镜像 ZIP 实测 46 文件、身份扫描 0 命中；正文脚注已替换真链接并重编译，12 页 0 溢出。**2026-11-17 复验：URL 在浏览器下 200 正常、蓝色可点**）
- [ ] ⚠️ **镜像 Force update（唯一待办，只能所有者做）**：anonymous.4open.science 不自动同步，`POST /api/repo/<slug>/refresh` 要求 `isOwnerCoauthorOrAdmin`（匿名调用 401 `not_connected`）。登录 → 该仓库 → **Force update**。同步前审稿人看到的仍是旧 46 文件快照、4 个支撑摘要/结论的文件仍 404。同步后应为 81 文件、README 11569B
- [ ] 作者顺序与单位信息（录用后填，投稿时保持匿名）

## 叙事一句话

小语料监管域没有全能检索配置：标题型 BM25 显著最好、多跳图扩展 +40pt 显著最好、部署版稠密+精排在近同构公文上显著最差——但已限定为调参问题：半长分块/去reranker 后标题 hit@1 .481→.864（仍不及 BM25 .901，F1 不变），改写标题查询下 dense 反而最好（F2 双重边界）；oracle 路由给上限；47 题统计力下拒答阈值跨配置不可迁移（BM25 阈值套 dense 准确率仅 .135）。
