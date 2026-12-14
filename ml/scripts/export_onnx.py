#!/usr/bin/env python3
"""探海灵眸 Oceanus — 模型导出脚本（ONNX / TensorRT / RKNN）。

★ 这段代码里最重要的一件事：**RK3588 不能用官方 ultralytics 导出**
──────────────────────────────────────────────────────────
官方 ultralytics 导出的 YOLOv8/v11 ONNX，在 RK3588 的 NPU 上转换时
会因为 DFL（Distribution Focal Loss）层的张量布局与 rknn-toolkit2
期望的不一致而报错或产出错误结果。

正确做法是用瑞芯微维护的分支：
    pip install git+https://github.com/airockchip/ultralytics_yolov8.git
该分支改了检测头结构（把 DFL 拆开、去掉多余转置），使 ONNX 能被
rknn-toolkit2 正确解析。

所以本脚本对 rk3588 目标会**检测当前 ultralytics 是否为 airockchip 分支**，
不是就明确报错，而不是让你导出一个跑不通的模型。

用法
────
    # ONNX（Jetson / x86 服务器用）
    python export_onnx.py --weights runs/seasight/stage2/weights/best.pt

    # TensorRT（Jetson 上先导 ONNX 再 trtexec）
    python export_onnx.py --weights best.pt --target tensorrt

    # RK3588（需先装 airockchip 分支）
    python export_onnx.py --weights best.pt --target rk3588

    # 只验证已导出的 ONNX 是否能正常推理
    python export_onnx.py --verify model.onnx
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

LEGACY_CLASS_NAMES = ["foam", "plastic", "fishing_gear", "other"]
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")

# RK3588 必须使用的分支
AIROCKCHIP_REPO = "airockchip/ultralytics_yolov8"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_manifest(path: Path | None) -> dict[str, Any]:
    """读取并校验导出/验证所需的严格模型清单。"""
    if path is None:
        return {}
    if not path.is_file():
        raise ValueError(f"模型清单不存在：{path}")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"模型清单无法读取或解析：{exc}") from exc
    if not isinstance(manifest, dict):
        raise ValueError("模型清单根节点必须是 JSON object")
    if manifest.get("schema_version") != "1.0":
        raise ValueError("模型清单 schema_version 必须为 1.0")

    classes = manifest.get("classes")
    if (
        not isinstance(classes, list)
        or not classes
        or any(not str(item).strip() for item in classes)
        or len(set(map(str, classes))) != len(classes)
    ):
        raise ValueError("模型清单 classes 必须是非空、无重复的字符串数组")

    model_input = manifest.get("input")
    if not isinstance(model_input, dict):
        raise ValueError("模型清单 input 必须是 object")
    shape = model_input.get("shape")
    if (
        not isinstance(shape, list)
        or len(shape) != 4
        or any(not isinstance(dim, int) for dim in shape)
        or shape[0] != 1
        or shape[1] != 3
        or shape[2] != shape[3]
    ):
        raise ValueError(f"模型清单 input.shape 非法：{shape}")
    if str(model_input.get("color_space") or "").upper() != "RGB":
        raise ValueError("模型清单 input.color_space 必须为 RGB")
    if str(model_input.get("channel_order") or "").upper() != "NCHW":
        raise ValueError("模型清单 input.channel_order 必须为 NCHW")
    if str(model_input.get("normalization") or "") != "0..1":
        raise ValueError("模型清单 input.normalization 必须为 0..1")
    if str(model_input.get("resize_policy") or "").lower() != "letterbox":
        raise ValueError("模型清单 input.resize_policy 必须为 letterbox")
    if model_input.get("pad_value") != 114:
        raise ValueError("模型清单 input.pad_value 必须为 114")

    model_output = manifest.get("output")
    expected_channels = 4 + len(classes)
    if not isinstance(model_output, dict):
        raise ValueError("模型清单 output 必须是 object")
    if model_output.get("expected_channels") != expected_channels:
        raise ValueError(
            f"模型清单 output.expected_channels 必须为 {expected_channels}"
        )

    artifact = manifest.get("artifact")
    if not isinstance(artifact, dict):
        raise ValueError("模型清单 artifact 必须是 object")
    declared_sha = str(artifact.get("sha256") or "").strip().lower()
    if not SHA256_PATTERN.fullmatch(declared_sha):
        raise ValueError("模型清单 artifact.sha256 必须是 64 位小写十六进制")
    return manifest


def manifest_spec(manifest: dict[str, Any]) -> tuple[list[str], list[int], str, int, str]:
    """返回类别、输入形状、输入名、输出通道数、声明 SHA。"""
    if not manifest:
        return list(LEGACY_CLASS_NAMES), [1, 3, 640, 640], "images", 8, ""
    classes = [str(item) for item in manifest["classes"]]
    model_input = manifest["input"]
    model_output = manifest["output"]
    return (
        classes,
        [int(dim) for dim in model_input["shape"]],
        str(model_input.get("name") or ""),
        int(model_output["expected_channels"]),
        str(manifest["artifact"]["sha256"]).lower(),
    )


def _shape_as_ints(shape: Any) -> list[int] | None:
    if not isinstance(shape, (list, tuple)):
        return None
    try:
        return [int(dim) for dim in shape]
    except (TypeError, ValueError):
        return None


def session_class_names(session: Any) -> list[str]:
    """读取 Ultralytics ONNX metadata 中的实际类别名。"""
    try:
        metadata = getattr(session.get_modelmeta(), "custom_metadata_map", {})
        raw_names = metadata.get("names") if isinstance(metadata, dict) else None
        parsed = ast.literal_eval(raw_names) if isinstance(raw_names, str) else raw_names
    except (AttributeError, SyntaxError, ValueError, TypeError):
        return []
    if isinstance(parsed, dict):
        indexed: list[tuple[int, str]] = []
        for key, value in parsed.items():
            try:
                index = int(key)
            except (TypeError, ValueError):
                return []
            name = str(value).strip()
            if not name:
                return []
            indexed.append((index, name))
        indexed.sort()
        if [index for index, _ in indexed] != list(range(len(indexed))):
            return []
        return [name for _, name in indexed]
    if isinstance(parsed, (list, tuple)):
        names = [str(item).strip() for item in parsed]
        if names and all(names):
            return names
    return []


def check_ultralytics_flavor(target: str) -> tuple[bool, str]:
    """检测当前安装的 ultralytics 是否适用于目标平台。

    返回 (是否可以继续, 说明信息)
    """
    try:
        import ultralytics
        version = getattr(ultralytics, "__version__", "unknown")
    except ImportError:
        return False, "未安装 ultralytics：pip install ultralytics"

    # 判断是否为 airockchip 分支：该分支会在版本号或模块里留痕
    is_airockchip = False
    try:
        import ultralytics
        module_file = getattr(ultralytics, "__file__", "") or ""
        # airockchip 分支的 head.py 里有 rknn 相关改动痕迹
        head_path = Path(module_file).parent / "nn" / "modules" / "head.py"
        if head_path.exists():
            content = head_path.read_text(encoding="utf-8", errors="ignore")
            is_airockchip = "rknn" in content.lower() or "dfl" in content.lower() and "cv2" in content
    except Exception:   # noqa: BLE001
        pass

    if target == "rk3588" and not is_airockchip:
        return False, (
            f"导 RK3588 用的模型必须用瑞芯微分支，当前是官方 ultralytics {version}。\n"
            f"        请执行：\n"
            f"          pip uninstall -y ultralytics\n"
            f"          pip install git+https://github.com/{AIROCKCHIP_REPO}.git\n"
            f"        官方版本导出的 ONNX 在 rknn-toolkit2 转换时会因 DFL 层\n"
            f"        张量布局不匹配而失败（或转换成功但推理结果错误）。"
        )

    return True, f"ultralytics {version}" + ("（airockchip 分支）" if is_airockchip else "")


def export_onnx(weights: Path, args: argparse.Namespace) -> Path | None:
    """导出 ONNX。"""
    from ultralytics import YOLO

    print(f"\n[导出] ONNX  ← {weights}")

    # ★ RK3588 时的处理：用模型自带的 rknn 导出（airockchip 分支支持 format='rknn'）
    if args.target == "rk3588":
        model = YOLO(str(weights))
        print("  使用 airockchip 分支的 rknn 导出路径")
        try:
            out = model.export(format="rknn", imgsz=args.imgsz, name="rk3588")
            print(f"  ✓ 已导出：{out}")
            print("  下一步：用 rknn-toolkit2 在 PC 上转 .rknn，再部署到板端")
            return Path(out) if out else None
        except Exception as exc:   # noqa: BLE001
            print(f"  ✗ rknn 导出失败：{exc}")
            print("    提示：rknn 导出需要在 x86 Linux 上跑，Windows 不支持。")
            return None

    model = YOLO(str(weights))
    out = model.export(
        format="onnx",
        imgsz=args.imgsz,
        opset=args.opset,
        simplify=True,
        dynamic=False,   # 固定 batch=1
        nms=False,       # ★ NMS 交给推理侧，便于动态调阈值
        half=False,      # FP16 交给 TensorRT，避免 ONNX 算子兼容问题
    )
    print(f"  ✓ 已导出：{out}")
    return Path(out) if out else None


def export_tensorrt(onnx_path: Path, args: argparse.Namespace) -> None:
    """给出 TensorRT 转换命令（Jetson 上执行）。

    不在脚本里直接调 trtexec：TensorRT 版本与 CUDA 强绑定，
    在开发机上转出的 engine 不能跨设备复用，必须在目标机上转。
    """
    print("\n[Jetson / TensorRT] 请在**目标设备**上执行：")
    print(f"""
    /usr/src/tensorrt/bin/trtexec \\
        --onnx={onnx_path} \\
        --saveEngine={onnx_path.with_suffix('.engine')} \\
        --fp16 \\
        --workspace=2048 \\
        --minShapes=images:1x3x{args.imgsz}x{args.imgsz} \\
        --optShapes=images:1x3x{args.imgsz}x{args.imgsz} \\
        --maxShapes=images:1x3x{args.imgsz}x{args.imgsz}

  注意事项：
    · engine 与 TensorRT 版本、GPU 架构强绑定，换设备必须重转
    · Jetson 上用 jetpack 自带的 TensorRT，不要 pip 装
    · 加 --fp16 即可，INT8 需要校准集，备赛阶段收益不大
""")


def verify_onnx(
    onnx_path: Path,
    imgsz: int,
    manifest_path: Path | None = None,
) -> bool:
    """验证 ONNX 模型能否正常加载与推理。

    这一步很重要：导出后的模型必须验证一次。
    常见问题：输出形状不对、opset 不兼容、被 simplify 破坏结构。
    """
    print(f"\n[验证] {onnx_path}")

    if not onnx_path.exists():
        print(f"  ✗ 文件不存在：{onnx_path}")
        return False

    try:
        manifest = load_manifest(manifest_path)
    except ValueError as exc:
        print(f"  ✗ 模型清单无效：{exc}")
        return False
    classes, expected_shape, expected_input_name, expected_channels, declared_sha = (
        manifest_spec(manifest)
    )
    expected_size = expected_shape[-1]
    if imgsz != expected_size:
        print(
            f"  ✗ 验证输入尺寸 {imgsz} 与模型清单输入尺寸 {expected_size} 不一致"
        )
        return False

    actual_sha = sha256_file(onnx_path)
    print(f"  SHA-256：{actual_sha}")
    if declared_sha:
        if actual_sha != declared_sha:
            print(f"  ✗ 文件 SHA 与清单不一致：declared={declared_sha}")
            return False
        print("  ✓ 文件 SHA-256 与清单一致")

    try:
        import numpy as np
        import onnxruntime as ort
    except ImportError:
        print("  ✗ 缺少 onnxruntime / numpy，无法证明模型可用")
        print("    pip install onnxruntime numpy")
        return False

    try:
        providers = ort.get_available_providers()
        print(f"  可用推理后端：{', '.join(providers)}")

        session = ort.InferenceSession(str(onnx_path), providers=providers)
    except Exception as exc:   # noqa: BLE001
        print(f"  ✗ 加载失败：{exc}")
        return False

    inp = session.get_inputs()[0]
    print(f"  输入：name={inp.name} shape={inp.shape} type={inp.type}")
    actual_shape = _shape_as_ints(inp.shape)
    if actual_shape != expected_shape:
        print(f"  ✗ 输入形状 {inp.shape} 与清单约定 {expected_shape} 不一致")
        return False
    if expected_input_name and inp.name != expected_input_name:
        print(f"  ✗ 输入名 {inp.name!r} 与清单 {expected_input_name!r} 不一致")
        return False
    if inp.type and "float" not in inp.type.lower():
        print(f"  ✗ 输入类型必须为 float，实际为 {inp.type}")
        return False

    for out in session.get_outputs():
        print(f"  输出：name={out.name} shape={out.shape}")

    output_shape = _shape_as_ints(session.get_outputs()[0].shape)
    if output_shape is None or len(output_shape) != 3 or output_shape[0] != 1:
        print(f"  ✗ 首输出必须是 batch=1 的三维静态张量，实际为 {output_shape}")
        return False
    if output_shape[-1] != 6 and expected_channels not in output_shape[1:]:
        print(
            f"  ✗ 输出形状 {output_shape} 与 {len(classes)} 类模型不匹配："
            f"预期通道 {expected_channels}（4+{len(classes)}）"
        )
        return False

    metadata_classes = session_class_names(session)
    if manifest and not metadata_classes:
        print("  ✗ 严格清单模式下 ONNX metadata 缺少可核验的 names 类别")
        return False
    if metadata_classes and metadata_classes != classes:
        print(f"  ✗ ONNX metadata 类别 {metadata_classes} 与模型清单 {classes} 不一致")
        return False
    if not metadata_classes:
        print("  ⚠ ONNX metadata 无 names；仅按清单/旧契约继续验证")

    # 跑一次真实推理（随机输入）
    try:
        import numpy as np

        dummy = np.random.default_rng(0).random(
            (1, 3, imgsz, imgsz), dtype=np.float32
        )
        result = session.run(None, {inp.name: dummy})
        print(f"  ✓ 推理成功，输出张量数：{len(result)}")
        for i, arr in enumerate(result):
            print(f"    输出[{i}] shape={arr.shape} dtype={arr.dtype}")
    except Exception as exc:   # noqa: BLE001
        print(f"  ✗ 推理失败：{exc}")
        return False

    result_shape = list(result[0].shape)
    if result_shape != output_shape:
        print(f"  ✗ 实际输出形状 {result_shape} 与声明 {output_shape} 不一致")
        return False
    print(
        f"  ✓ 输入、输出、SHA 与类别契约一致：classes={classes} "
        f"channels={expected_channels}"
    )

    return True


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="探海灵眸 — 模型导出")
    parser.add_argument("--weights", default=None, help="训练产出的 .pt 权重")
    parser.add_argument(
        "--target", default="onnx", choices=["onnx", "tensorrt", "rk3588"], help="目标平台"
    )
    parser.add_argument("--imgsz", type=int, default=640, help="输入分辨率")
    parser.add_argument("--opset", type=int, default=17, help="ONNX opset")
    parser.add_argument("--verify", default=None, help="只验证已有的 ONNX 文件")
    parser.add_argument(
        "--manifest",
        default=None,
        help="严格模型清单 JSON；提供后校验类别、输入、输出与 SHA-256",
    )
    parser.add_argument("--skip-check", action="store_true", help="跳过 ultralytics 分支检查")
    return parser.parse_args()


def main() -> int:
    # Windows 中文控制台/重定向管道可能是 GBK，统一成 UTF-8 避免
    # 校验符号在日志采集阶段抛 UnicodeEncodeError。
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")

    args = parse_args()

    print("=" * 66)
    print("  探海灵眸 Oceanus — 模型导出")
    print("=" * 66)

    manifest_path = Path(args.manifest) if args.manifest else None
    try:
        manifest = load_manifest(manifest_path)
    except ValueError as exc:
        print(f"[错误] 模型清单无效：{exc}")
        return 1
    if manifest:
        expected_size = int(manifest["input"]["shape"][-1])
        if args.imgsz != expected_size:
            print(
                f"[错误] --imgsz={args.imgsz} 与模型清单输入尺寸 "
                f"{expected_size} 不一致"
            )
            return 1
        args.imgsz = expected_size

    # ---------- 只做验证 ----------
    if args.verify:
        ok = verify_onnx(Path(args.verify), args.imgsz, manifest_path)
        return 0 if ok else 1

    if not args.weights:
        print("[错误] 需要 --weights 指定权重文件，或 --verify 指定 ONNX 文件")
        return 1

    weights = Path(args.weights)
    if not weights.exists():
        print(f"[错误] 权重文件不存在：{weights}")
        return 1

    # ---------- 平台适配检查 ----------
    print(f"\n[1/3] 平台适配检查（目标：{args.target}）")
    if args.skip_check:
        print("  （已跳过）")
    else:
        ok, msg = check_ultralytics_flavor(args.target)
        if not ok:
            print(f"  ✗ {msg}")
            return 1
        print(f"  ✓ {msg}")

    # ---------- 导出 ----------
    print("\n[2/3] 导出")
    onnx_path = export_onnx(weights, args)
    if onnx_path is None:
        return 1
    if not onnx_path.exists():
        # ultralytics 有时返回相对路径，兜底查找
        candidate = weights.with_suffix(".onnx")
        if candidate.exists():
            onnx_path = candidate
        else:
            print(f"  ⚠ 未找到导出文件，请检查输出目录：{onnx_path}")
            return 1

    # ---------- 验证与后续指引 ----------
    print("\n[3/3] 验证与部署指引")
    if not verify_onnx(onnx_path, args.imgsz, manifest_path):
        print("[错误] 导出后验证失败，不能把该 ONNX 作为可交付模型")
        return 1

    if args.target == "tensorrt":
        export_tensorrt(onnx_path, args)
    elif args.target == "rk3588":
        print("""
[RK3588] 后续步骤（在 x86 Linux 上执行）：
    1. 用 rknn-toolkit2 转换：
         from rknn.api import RKNN
         rknn = RKNN()
         rknn.config(mean_values=[[0,0,0]], std_values=[[255,255,255]],
                     target_platform='rk3588')
         rknn.load_onnx(model='best.onnx')
         rknn.build(do_quantization=True, dataset='calib.txt')
         rknn.export_rknn('best.rknn')
    2. 拷到板端，用 rknn-toolkit-lite2 推理
    3. 量化校准集建议 200~500 张真实海面图（含空镜头）
""")
    else:
        print(f"""
[ONNX] 部署方式：
    · 服务器 / PC：onnxruntime（CPU）或 onnxruntime-gpu（CUDA）
    · Jetson：先转 TensorRT engine（见 --target tensorrt）
    · AI 推理服务会自动探测可用后端，把模型放到 models/ 目录即可：
        cp {onnx_path} ../../backend/models/det_v0.1.0.onnx
      然后调用 POST /infer/reload 热加载，不必重启服务
""")

    print("=" * 66)
    return 0


if __name__ == "__main__":
    sys.exit(main())
