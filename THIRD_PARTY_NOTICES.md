# 第三方组件、模型与数据许可说明

> 版本：2026-11-24。本文件用于竞赛源码快照的许可边界披露，不构成法律意见。

## 1. 本项目代码

仓库原创代码以根目录 `LICENSE` 的 MIT 许可发布。MIT 许可不自动覆盖第三方代码、模型权重、数据集、商标或云平台服务；这些部分遵循各自许可与使用条款。

## 2. YOLO / Ultralytics 模型

- 当前平台检测产物：`ml/models/best.onnx`。
- 模型标识：`floatwaste-yolo11s-seed0`，版本 `onnx640-seed0-20261121`。
- 训练底座：Ultralytics YOLO11s；训练记录版本为 Ultralytics `8.4.115`。
- 边缘抓取通道另含 `edge/grasp/models/active/best.onnx`，与平台检测模型不是同一文件。
- 上游 YOLO11 权重及 Ultralytics 默认许可涉及 **AGPL-3.0**。不得因为仓库根目录是 MIT 就将上述模型或相关衍生代码宣称为 MIT。
- 本快照保留模型 manifest、类别映射、评测/导出脚本与来源说明，但**不宣称已完成 AGPL 合规审查或取得商用授权**。正式公开分发、商业部署或再许可前，须由权利人完成许可复核，并按适用许可提供对应源码、授权与归属声明。

## 3. ONNX Runtime 与依赖

- 生产推理依赖固定为 `onnxruntime==1.20.1`；本次真实加载验收环境为 `1.32.0`，两者不得混写。
- OpenCV、NumPy、Pillow、FastAPI、Vue、PostgreSQL/PostGIS、Redis、EMQX、MinIO、go2rtc 等依赖按各自发行版许可使用。
- Python 与 Node 依赖以随包 requirements、package.json 和 lock 文件为准；本说明不替代各依赖自带的完整许可文本。

## 4. SC-FloatWaste 公开基准

- 名称：SC-FloatWaste / FloatWaste。
- 数据许可：CC BY 4.0。
- 来源：HuggingFace `OliviaWuYJ/sc-floatwaste`；Zenodo DOI `10.5281/zenodo.21934286`。
- 本源码快照**不打包数据集图片**。公开基准指标仅适用于该数据集的官方 val 确定性 400 图 / 1,490 框子集，不是连江现场、真实海域或本项目设备实测精度。
- 再使用数据或发布派生结果时，应保留来源、许可与变更说明。

## 5. 华为平台与商标

Nexent、ModelEngine、AgentArts 等名称和平台能力归各自权利人所有。本项目仅描述技术集成与实测边界，不表示平台背书、官方认证或奖项承诺。托管平台验收受阻时，不得以本地同轨迹测试替代托管闭环证据。

## 6. 发布前检查

1. 核对 `ml/models/model_manifest.json` 的模型哈希、训练底座与许可边界。
2. 核对 `docs/competitions/public-floatwaste-benchmark.md` 的数据来源与指标边界。
3. 核对 `RELEASE_MANIFEST.json`、`SHA256SUMS.txt` 和 ZIP 外部 SHA-256。
4. 若新增第三方资产，必须同时补充许可、来源、版本和对应源码获取方式。
