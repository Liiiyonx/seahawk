"""AI 推理服务：把 YOLO 模型封装成平台可调用的 HTTP 服务。

为什么独立服务而不是库函数：
- 模型可能更新、可能换框架（ONNX ↔ TensorRT ↔ RKNN）
- 独立服务让算法组能单独发版，不影响平台

接口：
    POST /infer/detect   传入图片，返回检测结果
    GET  /infer/health   健康检查与当前模型版本
    POST /infer/reload   热加载新模型
"""

from __future__ import annotations

import ast
import hashlib
import hmac
import io
import json
import os
import re
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, Header, UploadFile
from fastapi.responses import JSONResponse
from loguru import logger
from pydantic import BaseModel

try:
    from .contracts import (
        ImageUploadError,
        read_validated_image,
        resolve_model_file,
        sanitize_ai_health,
    )
except ImportError:  # standalone image: ``ai.server``
    from contracts import (  # type: ignore[no-redef]
        ImageUploadError,
        read_validated_image,
        resolve_model_file,
        sanitize_ai_health,
    )

# 模型版本（由环境变量注入，事件表会记录此版本便于追溯）
MODEL_VERSION = os.getenv("AI_MODEL_VERSION", "det_v0.1.0")
MODEL_PATH = os.getenv("AI_MODEL_PATH", "/ml/models/best.onnx")
MODEL_MANIFEST_PATH = os.getenv("AI_MODEL_MANIFEST", "/ml/models/model_manifest.json")
MODEL_DIR = os.getenv(
    "AI_MODEL_DIR",
    str(Path(MODEL_PATH).expanduser().parent),
)
FALLBACK_MODEL_PATH = os.getenv("AI_FALLBACK_MODEL_PATH", "")
AI_RELOAD_TOKEN = os.getenv("AI_RELOAD_TOKEN", "")
ALLOW_STUB = os.getenv("AI_ALLOW_STUB", "false").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
CONF_THRESHOLD = float(os.getenv("AI_CONF_THRESHOLD", "0.25"))
IOU_THRESHOLD = float(os.getenv("AI_IOU_THRESHOLD", "0.45"))
INPUT_SIZE = int(os.getenv("AI_INPUT_SIZE", "640"))

# 旧四类模型的兼容回退。真实模型的类别顺序以 model_manifest.json 为准，
# 因为当前公开微调产物是单类 litter，不能沿用旧四类索引。
CLASS_NAMES = ["foam", "plastic", "fishing_gear", "other"]
CLASS_LABELS = {
    "foam": "泡沫类",
    "plastic": "塑胶类",
    "fishing_gear": "渔具类",
    "other": "其他",
    "litter": "漂浮垃圾",
}
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class AIUnavailableError(RuntimeError):
    """没有可用真实模型，且未显式允许 stub 调试输出。"""


class ManifestContractError(ValueError):
    """模型清单存在但不符合运行时准入契约。"""


class ImageDecodeError(ValueError):
    """图片魔数合法，但图像内容无法解码。"""


def _sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _artifact_name(path: str | None) -> str:
    """Return a display-safe file name without exposing its parent directory."""
    if not path:
        return ""
    return Path(path).name or "(未命名模型)"


def _public_reason(reason: str) -> str:
    """Redact configured absolute paths from user-visible diagnostics."""
    text = str(reason or "")
    paths = (
        MODEL_PATH,
        MODEL_MANIFEST_PATH,
        FALLBACK_MODEL_PATH,
        MODEL_DIR,
        getattr(detector, "_manifest_path", "") if "detector" in globals() else "",
    )
    for raw in sorted({str(item) for item in paths if item}, key=len, reverse=True):
        text = text.replace(raw, _artifact_name(raw))
    return text


def _safe_load_error(exc: Exception, candidate: str) -> str:
    """Keep the useful exception while replacing its path with a basename."""
    detail = str(exc).replace(str(candidate), _artifact_name(candidate))
    return f"{type(exc).__name__}: {detail}"


def _read_manifest(path: str) -> dict[str, Any]:
    """读取模型清单；文件不存在时返回空字典，存在但不合法时 fail closed。"""
    if not path or not Path(path).is_file():
        return {}
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError) as exc:
        raise ManifestContractError(f"模型清单无法读取或解析：{exc}") from exc
    if not isinstance(payload, dict):
        raise ManifestContractError("模型清单根节点必须是 JSON object")
    return payload


def _manifest_class_names(manifest: dict[str, Any]) -> list[str]:
    """读取清单类别；清单存在时格式不合法必须拒绝，不能悄悄回退。"""
    raw = manifest.get("classes")
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ManifestContractError("模型清单 classes 必须是字符串数组")
    names = [str(item).strip() for item in raw]
    if not names or any(not item for item in names) or len(set(names)) != len(names):
        raise ManifestContractError("模型清单 classes 不能为空、重复或包含空字符串")
    return names


def _validate_manifest_contract(manifest: dict[str, Any]) -> list[str]:
    """校验清单中的输入、输出和文件身份契约。"""
    schema_version = str(manifest.get("schema_version") or "").strip()
    if schema_version != "1.0":
        raise ManifestContractError(
            f"模型清单 schema_version 必须为 1.0，实际为 {schema_version or '(空)'}"
        )
    for field in ("model_id", "version", "task"):
        if not str(manifest.get(field) or "").strip():
            raise ManifestContractError(f"模型清单缺少必填字段：{field}")

    classes = _manifest_class_names(manifest)
    if not classes:
        raise ManifestContractError("模型清单缺少 classes")

    model_input = manifest.get("input")
    if not isinstance(model_input, dict):
        raise ManifestContractError("模型清单 input 必须是 object")
    expected_shape = [1, 3, INPUT_SIZE, INPUT_SIZE]
    if model_input.get("shape") != expected_shape:
        raise ManifestContractError(
            f"模型清单 input.shape={model_input.get('shape')}，"
            f"在线契约要求 {expected_shape}"
        )
    if str(model_input.get("color_space") or "").strip().upper() != "RGB":
        raise ManifestContractError("模型清单 input.color_space 必须为 RGB")
    if str(model_input.get("channel_order") or "").strip().upper() != "NCHW":
        raise ManifestContractError("模型清单 input.channel_order 必须为 NCHW")
    if str(model_input.get("normalization") or "").strip() != "0..1":
        raise ManifestContractError("模型清单 input.normalization 必须为 0..1")
    if str(model_input.get("resize_policy") or "").strip().lower() != "letterbox":
        raise ManifestContractError("模型清单 input.resize_policy 必须为 letterbox")
    if int(model_input.get("pad_value", -1)) != 114:
        raise ManifestContractError("模型清单 input.pad_value 必须为 114")

    model_output = manifest.get("output")
    if not isinstance(model_output, dict):
        raise ManifestContractError("模型清单 output 必须是 object")
    expected_channels = 4 + len(classes)
    if int(model_output.get("expected_channels", -1)) != expected_channels:
        raise ManifestContractError(
            f"模型清单 output.expected_channels 必须为 {expected_channels}"
        )
    output_shape = model_output.get("shape")
    if isinstance(output_shape, list) and len(output_shape) == 3:
        if expected_channels not in (output_shape[1], output_shape[2]):
            raise ManifestContractError(
                f"模型清单 output.shape={output_shape} 与 {expected_channels} 通道不一致"
            )

    artifact = manifest.get("artifact")
    if not isinstance(artifact, dict):
        raise ManifestContractError("模型清单 artifact 必须是 object")
    declared_sha = str(artifact.get("sha256") or "").strip().lower()
    if not SHA256_PATTERN.fullmatch(declared_sha):
        raise ManifestContractError("模型清单 artifact.sha256 必须是 64 位小写十六进制")
    return classes


def _shape_as_ints(shape: Any) -> list[int] | None:
    """把 ONNX 静态形状转成 int；动态维返回 None。"""
    if not isinstance(shape, (list, tuple)):
        return None
    try:
        return [int(dim) for dim in shape]
    except (TypeError, ValueError):
        return None


def _session_class_names(session: Any) -> list[str]:
    """从 Ultralytics ONNX metadata 的 names 字段读取实际类别。"""
    get_modelmeta = getattr(session, "get_modelmeta", None)
    if not callable(get_modelmeta):
        return []
    try:
        metadata = getattr(get_modelmeta(), "custom_metadata_map", {})
        raw_names = metadata.get("names") if isinstance(metadata, dict) else None
        parsed = ast.literal_eval(raw_names) if isinstance(raw_names, str) else raw_names
    except (SyntaxError, ValueError, TypeError):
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


def _validate_session_contract(
    session: Any,
    class_names: list[str],
    *,
    expected_shape: list[int] | tuple[int, ...],
    expected_input_name: str = "",
) -> None:
    """核对 ONNX 固定输入尺寸与输出类别通道，防止模型/清单错配。"""
    get_inputs = getattr(session, "get_inputs", None)
    if callable(get_inputs):
        inputs = get_inputs()
        if not inputs:
            raise ValueError("ONNX 未声明输入张量")
        first_input = inputs[0]
        shape = getattr(first_input, "shape", None)
        if _shape_as_ints(shape) != list(expected_shape):
            raise ValueError(
                f"ONNX 输入形状 {shape} 与在线契约 {list(expected_shape)} 不一致"
            )
        input_name = str(getattr(first_input, "name", "") or "")
        if expected_input_name and input_name != expected_input_name:
            raise ValueError(
                f"ONNX 输入名 {input_name!r} 与清单 {expected_input_name!r} 不一致"
            )
        input_type = str(getattr(first_input, "type", "") or "")
        if input_type and "float" not in input_type.lower():
            raise ValueError(f"ONNX 输入类型必须为 float，实际为 {input_type}")

    get_outputs = getattr(session, "get_outputs", None)
    if not callable(get_outputs):
        return
    outputs = get_outputs()
    if not outputs:
        raise ValueError("ONNX 未声明输出张量")
    shape = getattr(outputs[0], "shape", None)
    numeric = _shape_as_ints(shape)
    if numeric is None or len(numeric) != 3:
        raise ValueError(f"ONNX 输出形状必须是三维静态张量，实际为 {shape}")
    if numeric[0] != 1:
        raise ValueError(f"ONNX 输出 batch 必须为 1，实际为 {shape}")

    expected_channels = 4 + len(class_names)
    _, dim_1, dim_2 = numeric
    # 原始 YOLO 导出允许 (1, 4+nc, anchors) 或 (1, anchors, 4+nc)；
    # EfficientNMS 烘进图的固定 6 列格式不按类别通道数校验。
    if dim_2 == 6:
        return
    if expected_channels not in {dim_1, dim_2}:
        raise ValueError(
            f"ONNX 输出形状 {shape} 与清单类别数 {len(class_names)} 不匹配："
            f"预期通道 {expected_channels}（4+{len(class_names)}）"
        )


class Detector:
    """检测器封装。

    运行模式是公开契约的一部分：
    - real：主模型加载成功；
    - degraded：主模型不可用，但备用真实模型加载成功；
    - stub：没有真实模型，但显式打开 AI_ALLOW_STUB，仅用于接口调试；
    - unavailable：没有可验证的真实模型，拒绝返回伪造检测结果。
    """

    def __init__(
        self,
        *,
        allow_stub: bool | None = None,
        manifest_path: str | None = None,
    ) -> None:
        self.session: Any = None
        self.backend = "none"
        self.mode = "unavailable"
        self.reason = "模型尚未加载"
        self.model_version = MODEL_VERSION
        self.model_id = "floatwaste-detector"
        self.artifact = ""
        self.sha256 = ""
        self.manifest: dict[str, Any] = {}
        self.class_names: list[str] = list(CLASS_NAMES)
        self.class_source = "fallback"
        self.manifest_contract = "legacy"
        self.manifest_sha256 = ""
        self.loaded_at: datetime | None = None
        self.allow_stub = ALLOW_STUB if allow_stub is None else allow_stub
        self._manifest_path = manifest_path or MODEL_MANIFEST_PATH

    def load(self, model_path: str) -> bool:
        """加载主模型或备用真实模型；不得把加载失败伪装成推理成功。"""
        self.session = None
        self.sha256 = ""
        self.artifact = ""
        self.manifest_contract = "legacy"
        self.manifest_sha256 = ""
        self.loaded_at = datetime.now()
        candidates = [(model_path, "real")]
        if FALLBACK_MODEL_PATH and FALLBACK_MODEL_PATH != model_path:
            candidates.append((FALLBACK_MODEL_PATH, "degraded"))

        failures: list[str] = []
        source_manifest: dict[str, Any] = {}
        manifest_classes: list[str] = []
        manifest_present = bool(
            self._manifest_path and Path(self._manifest_path).is_file()
        )
        try:
            source_manifest = _read_manifest(self._manifest_path)
            if manifest_present:
                manifest_classes = _validate_manifest_contract(source_manifest)
                self.manifest_sha256 = _sha256_file(self._manifest_path)
                self.manifest_contract = "strict"
        except Exception as exc:   # noqa: BLE001
            failures.append(f"模型清单准入失败：{type(exc).__name__}: {exc}")
            logger.error(f"[AI] 模型清单准入失败：{exc}")

        artifact_manifest = source_manifest.get("artifact")
        declared_sha = (
            str(artifact_manifest.get("sha256") or "").strip().lower()
            if isinstance(artifact_manifest, dict)
            else ""
        )
        model_input = source_manifest.get("input")
        expected_input_shape = (
            list(model_input.get("shape"))
            if isinstance(model_input, dict) and isinstance(model_input.get("shape"), list)
            else [1, 3, INPUT_SIZE, INPUT_SIZE]
        )
        expected_input_name = (
            str(model_input.get("name") or "")
            if isinstance(model_input, dict)
            else ""
        )

        for candidate, success_mode in candidates:
            if not candidate or not os.path.isfile(candidate):
                failures.append(
                    f"模型文件不存在：{_artifact_name(candidate) or '(未配置)'}"
                )
                continue
            if os.path.getsize(candidate) <= 0:
                failures.append(f"模型文件为空：{_artifact_name(candidate)}")
                continue
            if manifest_present and not manifest_classes:
                failures.append(f"{Path(candidate).name} 因模型清单无效而拒绝加载")
                continue
            try:
                import onnxruntime as ort

                actual_sha = _sha256_file(candidate)
                if manifest_present and actual_sha != declared_sha:
                    raise ManifestContractError(
                        f"模型 SHA-256 与清单不一致：actual={actual_sha} "
                        f"declared={declared_sha}"
                    )
                providers = ort.get_available_providers()
                preferred = [
                    provider
                    for provider in (
                        "TensorrtExecutionProvider",
                        "CUDAExecutionProvider",
                        "CPUExecutionProvider",
                    )
                    if provider in providers
                ]
                self.session = ort.InferenceSession(candidate, providers=preferred or None)
                metadata_classes = _session_class_names(self.session)
                candidate_classes = manifest_classes or metadata_classes or list(CLASS_NAMES)
                if manifest_classes and metadata_classes and metadata_classes != manifest_classes:
                    raise ManifestContractError(
                        f"ONNX metadata 类别 {metadata_classes} "
                        f"与清单 {manifest_classes} 不一致"
                    )
                _validate_session_contract(
                    self.session,
                    candidate_classes,
                    expected_shape=expected_input_shape,
                    expected_input_name=expected_input_name,
                )
                self.backend = f"onnxruntime:{preferred[0] if preferred else 'CPU'}"
                self.sha256 = actual_sha
                self.artifact = Path(candidate).name
                self.class_names = candidate_classes
                self.class_source = (
                    "manifest"
                    if manifest_classes
                    else ("onnx_metadata" if metadata_classes else "fallback")
                )
                self.mode = success_mode
                self.reason = (
                    "主模型加载成功"
                    if success_mode == "real"
                    else f"主模型不可用，已切换到备用真实模型：{failures[-1] if failures else '未知原因'}"
                )
                self._build_manifest(source_manifest)
                logger.info(
                    f"[AI] 模型已加载：{_artifact_name(candidate)} 模式={self.mode} "
                    f"后端={self.backend} 类别={self.class_names} sha256={self.sha256}"
                )
                return True
            except Exception as exc:   # noqa: BLE001
                self.session = None
                safe_error = _safe_load_error(exc, candidate)
                failures.append(f"{_artifact_name(candidate)} 加载失败：{safe_error}")
                logger.error(
                    f"[AI] 模型加载失败：{_artifact_name(candidate)}：{safe_error}"
                )

        self.backend = "none"
        self.model_version = MODEL_VERSION
        self.model_id = "floatwaste-detector"
        self.class_names = list(CLASS_NAMES)
        self.class_source = "fallback"
        self.mode = "unavailable"
        self.reason = "；".join(failures) or "未配置可用模型"
        if self.allow_stub:
            self.backend = "stub"
            self.mode = "stub"
            self.reason = f"{self.reason}；已显式启用 AI_ALLOW_STUB 调试输出"
            logger.warning(f"[AI] 进入显式 stub 调试模式：{self.reason}")
        else:
            logger.error(f"[AI] 无可用真实模型，服务进入 unavailable：{self.reason}")
        self._build_manifest(source_manifest)
        return False

    def _build_manifest(
        self,
        source: dict[str, Any] | None = None,
    ) -> None:
        if source is None:
            try:
                source = _read_manifest(self._manifest_path)
            except ManifestContractError:
                source = {}
        configured_version = str(source.get("version") or self.model_version).strip()
        self.model_id = str(source.get("model_id") or "floatwaste-detector").strip()
        self.model_version = configured_version or MODEL_VERSION
        artifact_manifest = source.get("artifact")
        declared_sha = (
            str(artifact_manifest.get("sha256") or "").strip().lower()
            if isinstance(artifact_manifest, dict)
            else ""
        )
        self.manifest = {
            "model_id": self.model_id,
            "version": self.model_version,
            "backend": self.backend,
            "artifact": self.artifact,
            "sha256": self.sha256,
            "mode": self.mode,
            "reason": self.reason,
            "classes": list(self.class_names),
            "class_source": self.class_source,
            "manifest_contract": self.manifest_contract,
            "input_size": INPUT_SIZE,
            "declared_sha256": declared_sha,
            "sha256_match": bool(declared_sha and declared_sha == self.sha256.lower()),
            "manifest_sha256": self.manifest_sha256,
        }

    def public_health(self, *, status: str) -> dict[str, Any]:
        """Return the allowlisted health contract without internal paths."""
        payload = {
            "status": status,
            "mode": self.mode,
            "reason": _public_reason(self.reason),
            "simulated_allowed": self.mode == "stub",
            "backend": self.backend,
            "model_version": self.model_version,
            "model_id": self.model_id,
            "artifact": self.artifact,
            "sha256": self.sha256,
            "classes": list(self.class_names),
            "input_size": INPUT_SIZE,
            "loaded_at": self.loaded_at.isoformat() if self.loaded_at else None,
            "manifest_contract": self.manifest_contract,
            "manifest_sha256": self.manifest_sha256,
            "declared_sha256": self.manifest.get("declared_sha256", ""),
            "sha256_match": self.manifest.get("sha256_match", False),
        }
        return sanitize_ai_health(payload)

    def infer(self, image_bytes: bytes) -> list[dict[str, Any]]:
        """执行推理。

        stub 模式下返回确定性模拟结果（基于图片字节数生成，
        保证同一图重复调用结果一致，便于测试）。
        """
        if self.mode == "unavailable" or (self.session is None and self.mode != "stub"):
            raise AIUnavailableError(self.reason or "没有可用的真实推理模型")
        if self.mode == "stub" or self.backend == "stub":
            return self._stub_infer(image_bytes)

        import numpy as np
        from PIL import Image

        try:
            image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        except (OSError, ValueError) as exc:
            raise ImageDecodeError("无法解析图片内容") from exc
        original_w, original_h = image.size

        # ★ letterbox：等比缩放 + 灰边填充，而不是直接 resize。
        #
        # 为什么不能直接 resize ——
        # 直接拉伸会让宽高比失真（1080p 是 16:9，640×640 是 1:1）。
        # 模型在训练时见到的是 letterbox 后的图（Ultralytics 默认），
        # 推理时不照做，框的位置与形状系统性偏移，
        # 越靠画面边缘偏移越大。
        #
        # 为什么要记录 pad ——
        # 后处理把框从 640×640 坐标系还原回原图时，必须先减掉 padding
        # 再除以缩放比。少了这一步，所有框都会朝左上角整体平移。
        resized, scale, pad_x, pad_y = _letterbox(image, INPUT_SIZE)

        arr = np.asarray(resized, dtype=np.float32) / 255.0
        arr = np.transpose(arr, (2, 0, 1))[None, ...]   # NCHW

        input_name = self.session.get_inputs()[0].name
        outputs = self.session.run(None, {input_name: arr})

        return self._postprocess(
            outputs,
            original_w,
            original_h,
            CONF_THRESHOLD,
            IOU_THRESHOLD,
            scale=scale,
            pad_x=pad_x,
            pad_y=pad_y,
        )

    def _postprocess(
        self,
        outputs: list[Any],
        orig_w: int,
        orig_h: int,
        conf_thres: float,
        iou_thres: float,
        scale: float = 1.0,
        pad_x: float = 0.0,
        pad_y: float = 0.0,
    ) -> list[dict[str, Any]]:
        """后处理：把模型输出解析成契约格式的检测列表。

        ★ 必须同时支持两种导出格式 —— 这是踩过的坑：

        | 导出方式 | 输出形状 | 含义 |
        | --- | --- | --- |
        | `nms=False`（本项目训练配置选它） | `(1, 4+nc, anchors)` | cx,cy,w,h + 类别分数 |
        | `nms=True`（EfficientNMS 烘进图） | `(1, N, 6)` | x1,y1,x2,y2,score,class_id |

        早期实现只认第一种，第二种会直接抛 ValueError（拿 6 个元素当
        4+nc 拆，类别分数取空）。因为一直没有真实模型（走的 stub），
        这个缺陷长期潜伏 —— 一旦真模型挂上去，推理接口当场 500。

        为什么不干脆只用一种：`nms=False` 便于部署后调 IoU 阈值
        （不同海域垃圾密度差异大），是我们的默认；但队友若为了
        省一次 NMS 而改成 `nms=True`，这里也必须能接住。
        """
        import numpy as np

        out = np.asarray(outputs[0])
        if out.ndim == 3:
            out = out[0]          # 去掉 batch 维 → (N, C) 或 (C, N)

        # ---- 格式判别：EfficientNMS 输出固定 6 列且末列为整数类别 ----
        if out.ndim == 2 and out.shape[-1] == 6:
            return self._parse_nms_baked(
                out, orig_w, orig_h, conf_thres, scale, pad_x, pad_y
            )

        # ---- 原始输出 (4+nc, anchors) → 转置成 (anchors, 4+nc) ----
        preds = out
        if preds.shape[0] < preds.shape[1]:
            preds = preds.T

        boxes: list[list[float]] = []
        scores: list[float] = []
        class_ids: list[int] = []

        for row in preds:
            cls_scores = row[4:]
            if cls_scores.size == 0:
                continue
            class_id = int(np.argmax(cls_scores))
            confidence = float(cls_scores[class_id])
            if confidence < conf_thres:
                continue
            cx, cy, w, h = row[0], row[1], row[2], row[3]
            boxes.append([
                float((cx - w / 2 - pad_x) / scale),
                float((cy - h / 2 - pad_y) / scale),
                float((cx + w / 2 - pad_x) / scale),
                float((cy + h / 2 - pad_y) / scale),
            ])
            scores.append(confidence)
            class_ids.append(class_id)

        # NMS（nms=False 导出时才需要自己算）
        keep = _nms(boxes, scores, iou_thres)
        return _build_results(
            boxes,
            scores,
            class_ids,
            keep,
            orig_w,
            orig_h,
            self.class_names,
        )

    def _parse_nms_baked(
        self,
        preds: Any,
        orig_w: int,
        orig_h: int,
        conf_thres: float,
        scale: float,
        pad_x: float,
        pad_y: float,
    ) -> list[dict[str, Any]]:
        """解析 EfficientNMS 已烘进图的输出：[x1,y1,x2,y2,score,class_id]。"""
        import numpy as np

        boxes: list[list[float]] = []
        scores: list[float] = []
        class_ids: list[int] = []

        for row in preds:
            confidence = float(row[4])
            if confidence < conf_thres:
                continue
            x1, y1, x2, y2 = (float(row[0]), float(row[1]), float(row[2]), float(row[3]))
            # 已烘 NMS 的坐标同样基于 letterbox 后的 640×640，需还原
            boxes.append([
                (x1 - pad_x) / scale,
                (y1 - pad_y) / scale,
                (x2 - pad_x) / scale,
                (y2 - pad_y) / scale,
            ])
            scores.append(confidence)
            class_ids.append(int(row[5]))

        # 图里已经做过 NMS，这里不再重复压制
        keep = list(range(len(boxes)))
        _ = np  # 保持 numpy 依赖显式，便于后续扩展
        return _build_results(
            boxes,
            scores,
            class_ids,
            keep,
            orig_w,
            orig_h,
            self.class_names,
        )

    def _stub_infer(self, image_bytes: bytes) -> list[dict[str, Any]]:
        """模拟推理（模型未就绪时保证平台可调试）。

        用字节哈希生成确定性结果——同一张图结果一致，便于写测试断言。
        """
        digest = int(hashlib.md5(image_bytes).hexdigest()[:8], 16)
        count = digest % 4 + 1                      # 1~4 个目标
        cls = self.class_names[digest % len(self.class_names)]

        results = []
        for i in range(count):
            seed = (digest >> (i * 4)) % 1000
            x1 = 100 + seed % 400
            y1 = 80 + (seed * 3) % 300
            results.append({
                "class": cls,
                "confidence": round(0.70 + (seed % 25) / 100, 4),
                "bbox": [x1, y1, x1 + 120, y1 + 90],
                "note": "stub 模式模拟结果（模型未加载）",
                "simulated": True,
            })
        return results


def _letterbox(image: Any, size: int, pad_value: int = 114) -> tuple[Any, float, float, float]:
    """等比缩放并灰边填充到 size×size。

    返回 `(填充后的图, scale, pad_x, pad_y)`，其中 scale 是缩放比
    （resized 边长 / 原边长），pad 是左右/上下各加的边宽。

    ★ 为什么 pad 值用 114 灰：Ultralytics 训练时的默认填充色就是 114，
      推理端必须与训练端一致。换成纯黑会让模型在图像边界处
      看到训练时从未见过的分布，边缘目标的置信度会莫名偏低。
    """
    from PIL import Image

    w, h = image.size
    if w == 0 or h == 0:
        return image.resize((size, size)), 1.0, 0.0, 0.0

    scale = min(size / w, size / h)
    new_w, new_h = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
    resized = image.resize((new_w, new_h), Image.BILINEAR)

    canvas = Image.new("RGB", (size, size), (pad_value, pad_value, pad_value))
    pad_x = (size - new_w) // 2
    pad_y = (size - new_h) // 2
    canvas.paste(resized, (pad_x, pad_y))

    # 用实际用到的整数形变比，而不是浮点 scale ——
    # resize 时 round 过，用浮点值还原会累积零点几像素的系统偏差
    return canvas, (new_w / w), float(pad_x), float(pad_y)


def _build_results(
    boxes: list[list[float]],
    scores: list[float],
    class_ids: list[int],
    keep: list[int],
    orig_w: int,
    orig_h: int,
    class_names: list[str] | None = None,
) -> list[dict[str, Any]]:
    """把框/分数/类别组装成契约格式，并裁剪到图像范围内。

    ★ 裁剪是必须的：letterbox 还原后，边缘目标的框可能落到负数或
      超出原图尺寸（padding 区域的预测）。契约（mqtt-topics.md）
      要求 bbox 是「设备原始分辨率下的像素坐标，原点左上」，
      前端按 bbox/分辨率 换算百分比定位 —— 越界的值会让框跑到
      容器外面去。所以在这里夹住再做整数化。
    """
    names = class_names or CLASS_NAMES
    results: list[dict[str, Any]] = []
    for idx in keep:
        x1, y1, x2, y2 = boxes[idx]
        x1 = max(0.0, min(float(orig_w), x1))
        y1 = max(0.0, min(float(orig_h), y1))
        x2 = max(0.0, min(float(orig_w), x2))
        y2 = max(0.0, min(float(orig_h), y2))
        # 裁剪后可能退化成一个点，直接丢弃 —— 没有面积的框不是有效目标
        if x2 - x1 < 1 or y2 - y1 < 1:
            continue
        cid = class_ids[idx]
        if not 0 <= cid < len(names):
            continue
        results.append({
            "class": names[cid],
            "confidence": round(float(scores[idx]), 4),
            "bbox": [int(x1), int(y1), int(x2), int(y2)],
        })
    return results


def _nms(boxes: list[list[float]], scores: list[float], iou_thres: float) -> list[int]:
    """非极大值抑制。"""
    if not boxes:
        return []

    import numpy as np

    boxes_arr = np.array(boxes, dtype=np.float32)
    scores_arr = np.array(scores, dtype=np.float32)

    x1, y1, x2, y2 = boxes_arr[:, 0], boxes_arr[:, 1], boxes_arr[:, 2], boxes_arr[:, 3]
    areas = (x2 - x1) * (y2 - y1)
    order = scores_arr.argsort()[::-1]

    keep: list[int] = []
    while order.size > 0:
        i = int(order[0])
        keep.append(i)
        if order.size == 1:
            break
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])
        w = np.maximum(0.0, xx2 - xx1)
        h = np.maximum(0.0, yy2 - yy1)
        inter = w * h
        iou = inter / (areas[i] + areas[order[1:]] - inter + 1e-6)
        remaining = np.where(iou <= iou_thres)[0]
        order = order[remaining + 1]
    return keep


# ----------------------------------------------------------------------
# FastAPI 应用
# ----------------------------------------------------------------------
detector = Detector(allow_stub=ALLOW_STUB, manifest_path=MODEL_MANIFEST_PATH)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    """启动时加载模型，关闭时释放。

    用 lifespan 而不是已废弃的 @app.on_event("startup")：
    on_event 在 FastAPI 新版本会持续告警，且多个 handler 的执行顺序
    没有保证 —— lifespan 里是普通顺序代码，加载逻辑一目了然。
    """
    detector.load(MODEL_PATH)
    logger.info(
        f"[AI] 服务启动，模式={detector.mode} 后端={detector.backend} "
        f"模型版本={detector.model_version}"
    )
    try:
        yield
    finally:
        logger.info("[AI] 服务关闭")


app = FastAPI(
    title="探海灵眸 AI 推理服务",
    version="0.1.0",
    description="海漂垃圾检测模型推理服务（独立进程，算法组可单独发版）",
    lifespan=lifespan,
)


@app.get("/infer/health", summary="健康检查")
async def health() -> JSONResponse:
    if detector.mode == "real":
        status = "ok"
    elif detector.mode == "unavailable":
        status = "unavailable"
    else:
        status = "degraded"
    http_status = 503 if detector.mode == "unavailable" else 200
    return JSONResponse(
        status_code=http_status,
        content=detector.public_health(status=status),
    )


@app.post("/infer/detect", summary="目标检测")
async def detect(file: UploadFile = File(...)) -> dict:
    """传入图片，返回检测结果。

    返回格式与边缘端事件报文中的 detections 字段一致，
    便于边缘盒直接组装上报。
    """
    start = time.perf_counter()
    try:
        image_bytes, _media_type = await read_validated_image(file)
    except ImageUploadError as exc:
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.code, "message": exc.message, "data": None},
        )

    try:
        detections = detector.infer(image_bytes)
    except AIUnavailableError as exc:
        return JSONResponse(
            status_code=503,
            content={
                "code": 5001,
                "message": f"AI 模型不可用：{_public_reason(str(exc))}",
                "data": {
                    "mode": "unavailable",
                    "simulated": False,
                    "model_version": detector.model_version,
                    "reason": _public_reason(detector.reason),
                },
            },
        )
    except ImageDecodeError:
        return JSONResponse(
            status_code=400,
            content={"code": 4001, "message": "无法解析图片内容", "data": None},
        )
    except Exception as exc:   # noqa: BLE001
        logger.exception(
            f"[AI] 推理失败：{type(exc).__name__}: {_public_reason(str(exc))}"
        )
        return JSONResponse(
            status_code=500,
            content={
                "code": 5002,
                "message": "推理失败，请检查输入图片与模型状态",
                "data": {
                    "mode": detector.mode,
                    "simulated": detector.mode == "stub",
                    "model_version": detector.model_version,
                },
            },
        )

    elapsed_ms = (time.perf_counter() - start) * 1000

    # 聚合结果（与边缘端 aggregate 结构一致）
    main_class = detections[0]["class"] if detections else None
    aggregate = {
        "main_class": main_class,
        "count": len(detections),
        "max_confidence": max((d["confidence"] for d in detections), default=0.0),
        "class_counts": {
            name: sum(1 for item in detections if item["class"] == name)
            for name in dict.fromkeys(item["class"] for item in detections)
        },
    }

    return {
        "code": 0,
        "message": "ok",
        "data": {
            "detections": detections,
            "aggregate": aggregate,
            "model_version": detector.model_version,
            "model_id": detector.model_id,
            "backend": detector.backend,
            "mode": detector.mode,
            "simulated": detector.mode == "stub",
            "sha256": detector.sha256,
            "elapsed_ms": round(elapsed_ms, 2),
        },
    }


@app.post("/infer/reload", summary="热加载模型")
async def reload_model(
    model_path: str | None = Form(default=None),
    control_token: str | None = Header(default=None, alias="X-AI-Control-Token"),
) -> JSONResponse:
    """受控热加载；失败时保留当前可用模型，不降低线上可用性。"""
    global detector

    configured = str(AI_RELOAD_TOKEN or "")
    supplied = str(control_token or "")
    if not configured or not supplied or not hmac.compare_digest(configured, supplied):
        return JSONResponse(
            status_code=403,
            content={
                "code": 4004,
                "message": "热加载控制令牌无效或未配置",
                "data": None,
            },
        )

    try:
        target = resolve_model_file(
            MODEL_DIR,
            model_path,
            default_path=MODEL_PATH,
        )
    except (OSError, ValueError):
        return JSONResponse(
            status_code=400,
            content={
                "code": 4005,
                "message": "模型路径必须是受控目录内的 .onnx 文件",
                "data": None,
            },
        )

    previous = detector
    candidate = Detector(
        allow_stub=previous.allow_stub,
        manifest_path=previous._manifest_path,
    )
    success = candidate.load(str(target))
    if success and candidate.mode in {"real", "degraded"}:
        detector = candidate
        message = "模型已原子重载"
        http_status = 200
        code = 0
    else:
        message = "新模型未通过准入，现有服务保持不变"
        http_status = 503
        code = 5001

    return JSONResponse(
        status_code=http_status,
        content={
            "code": code,
            "message": message,
            "data": sanitize_ai_health(
                {
                    "mode": candidate.mode,
                    "reason": _public_reason(candidate.reason),
                    "simulated": candidate.mode == "stub",
                    "backend": candidate.backend,
                    "model_version": candidate.model_version,
                    "sha256": candidate.sha256,
                    "artifact": candidate.artifact,
                }
            ),
        },
    )
