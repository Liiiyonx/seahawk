# OCEANS 2027 Aberdeen 投稿包

## 官网已确认（2026-12-07 复核）

- 会期：**2027 年 6 月 21–24 日**，P&J Live，Aberdeen。
- 摘要提交开放：2026 年 10 月 1 日；**摘要截止：2027 年 1 月 15 日**。
- 作者通知：2027 年 3 月；**终稿截止：2027 年 5 月 24 日**。
- 主投方向：Environmental Challenges and Solutions；备选 Digital Innovation in Oceans。
- 来源：[官网](https://aberdeen27.oceansconference.org/)、[Call for Abstracts](https://aberdeen27.oceansconference.org/2027-call-for-abstracts/)、[Important Dates](https://aberdeen27.oceansconference.org/important-dates/)。

官网公开页区分“摘要截止”和“终稿截止”，没有公开声明 1 月 15 日必须交全文。截止时区未在已读取页面公布。

OCEANS 系列官方作者说明（2022 年页面，非 2027 专项）确认：技术全文 4–10 页（含图与参考文献）、US Letter 8.5×11、IEEE Word/LaTeX 模板、IEEE PDF eXpress。当前 7 页全文按该系列规则在范围内；2027 门户是否另有覆盖尚未登录核实。来源：[Instructions for Authors (OCEANS 2022)](https://hamptonroads22.oceansconference.org/program/instructions-for-authors/)。

## 当前交付物

| 文件 | 作用 |
| --- | --- |
| `main_v4.tex` / `main_v4.pdf` | 英文全文；最近一次本地编译为 7 页、US Letter、PDF 1.5 |
| `extended_abstract_v4.tex` / `extended_abstract_v4.pdf` | 两页扩展摘要；最近一次为 971 词、2 页 |
| `submission/portal_short_abstract.txt` | 门户短摘要与独立标题、关键词字段 |
| `submission/ai_use_disclosure.txt` | 中英文 AI 使用披露及证据索引 |
| `submission/OCEANS2027_sprint_plan_status_20261129.docx` | 冲刺计划状态副本；首页状态优先，原始桌面计划书未改 |
| `review_20261207/` | 教师审阅副本；文件名标准化，内容与 canonical PDF 字节一致（未跟踪） |
| `tables_v4/`、`figures/v4/` | 从归档结果生成的表格与矢量图；`tab_results_ea.tex` 为两页摘要的表格子集，A1–A4 消融在摘要正文报告 |
| `../artifacts/evidence-gate-eval-xl/` | 600 案例主基准、风险上限扫描、敏感性与审计产物 |
| `../artifacts/evidence-gate-drift-split/` | 实测漂流 A–F 六臂与复现审计 |

早期 `main.tex`、`main_rev.tex`、`main_v3.tex` 及 38 事件结果保留作版本沿革，不作为当前提交稿。

## 仍需登录门户或由作者确认

EventsAir 门户需登录，公开页无法核对以下字段。当前稿按保守口径准备，但**不得把这些内部假设写成已核实的 Aberdeen 2027 官方要求**：

- 短摘要 2250 字符上限（沿用 OCEANS 2026 Monterey 口径）。
- 扩展摘要 500–1000 词、最多 2 页及四要素结构。
- ORCID、版权、注册与现场报告要求，以及 2027 门户对全文页数/模板/PDF eXpress 的最终覆盖。
- AI 政策字段、摘要截止时区及是否允许摘要阶段附带全文。

确认入口：[投稿门户](https://abdn.eventsair.com/PresentationPortal/Account/Login?ReturnUrl=%2FPresentationPortal%2Fieee-oes-oceans-2027%2Foceans-abstract-submission-portal)；公开联系页为 [Contact 2027](https://aberdeen27.oceansconference.org/contact-2027/)。

## 本地编译与闸门

```bash
cd papers/oceans2027
pdflatex -interaction=nonstopmode main_v4.tex
pdflatex -interaction=nonstopmode main_v4.tex
pdflatex -interaction=nonstopmode extended_abstract_v4.tex
pdflatex -interaction=nonstopmode extended_abstract_v4.tex
```

在仓库根目录运行：

```bash
.venv/Scripts/python.exe scripts/verify_v4_numbers.py --selftest
.venv/Scripts/python.exe scripts/check_submission_consistency.py --selftest
.venv/Scripts/python.exe scripts/paper_wordcount.py
.venv/Scripts/python.exe scripts/run_evidence_gate_eval_xl.py --sensitivity-selftest
.venv/Scripts/python.exe scripts/run_evidence_gate_eval_xl.py --risk-selftest
.venv/Scripts/python.exe scripts/verify_drift_split_repro.py
.venv/Scripts/python.exe -m pytest backend/tests/test_evidence_gate.py -q
```

只刷新主基准的风险包络或敏感性产物时：

```bash
.venv/Scripts/python.exe scripts/run_evidence_gate_eval_xl.py --risk-only
.venv/Scripts/python.exe scripts/run_evidence_gate_eval_xl.py --sensitivity-only
```

专项重算按曲线点或敏感性格点写入 `artifacts/evidence-gate-eval-xl/checkpoints/`，中断后重跑同一命令即可续算。检查点签名绑定完整案例几何、时间戳、真值参数以及核心实现与登记表哈希；输入或实现变化后旧检查点自动失效。`--quick` 使用 5 次真值重复，实际次数记录在对应的 `*_rebuild_manifest.json`。

只刷新漂流分裂的风险曲线、保留主结果时：

```bash
.venv/Scripts/python.exe scripts/run_measured_drift_split.py --arms B,D --no-dose --risk-only
```

漂流主结果与曲线缓存签名绑定浮标 CSV、拟合参数、基础案例、真值重复与 bootstrap 次数、核心实现哈希；无签名或签名不匹配的旧缓存会被忽略，写入采用临时文件原子替换。需要忽略风险曲线缓存但仍保留主结果与剂量网格时，追加 `--force`。

## 提交阻塞与口径红线

- [ ] 确认署名方案：当前 PDF 为单作者 **Yongxiang Li**（School of Computing and Information Science, Fuzhou Institute of Technology；Liiiyonx@163.com）。如需加入导师或合作者，请提供真实姓名、单位、顺序与邮箱后重编译；作者占位已移除，未虚构任何合著者。
- [ ] 登录门户核对上列字段、模板与截止时区。
- [ ] E1 招募被试并完成 432 个判断；当前仅材料齐备。
- [ ] E3 独立专家盲标、E4 养殖区踏勘、E5 法律/领域复核、E6/E7 现场感知与硬件研究均未执行。
- [ ] 公开发布前完成全仓密钥与隐私审计；当前仅授权本地提交，不得推送。
- [x] 实测漂流 A–F 六臂已落盘；OU 参数同轨迹拟合并评测，仅样本内敏感性。
- [x] 风险对照按各系统自身结算分母，使用“共同不安全释放率上限”，不宣称等风险因果对比。
- [x] 代价、审批延迟和观测质量扫描统一同步重建 oracle 金标准；风险包络提供 `--risk-selftest`。
- [x] SITL 为 31 通过 + 1 建议；物理抓取模拟，不是海试。
