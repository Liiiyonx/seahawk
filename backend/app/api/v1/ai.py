"""AI 接口 —— OpenCV 分析、智能体目录与独立 ONNX 推理代理。

复用 `edge/detector` 的 CvDetector（零数据依赖的识别方案），
输出契约与事件上报一致（`{class, confidence, bbox}`），
演示/答辩时可现场上传图片看到真实检测框。

OpenCV 分析提供平台侧四类事件通道；独立 ONNX 当前原生单类 `litter`，
通过受控规则映射为 `other` 且强制人工复核。未知模型类别 fail closed，
不能静默回退到 `other`。ONNX 链路是否可用由 `/ai/model-status`
如实代理独立推理服务的运行模式与模型哈希。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, File, UploadFile
from pydantic import BaseModel

from app.core.config import settings
from app.core.deps import CurrentUser, require_authenticated, require_operator
from app.core.exceptions import ApiResponse, ErrorCode
from app.services.ai.contracts import (
    ImageUploadError,
    read_validated_image,
    sanitize_ai_health,
)
from app.services.model_classes import (
    CLASS_MAPPING_VERSION,
    ModelClassMappingError,
    map_model_class,
)

router = APIRouter()

# edge/detector 在 seahawk/ 根下，而 backend 运行时 sys.path 是 backend/。
# 这里把 seahawk 根加入 sys.path，才能 `from edge.detector.detector import CvDetector`。
_SEAHAWK_ROOT = Path(__file__).resolve().parents[4]
if str(_SEAHAWK_ROOT) not in sys.path:
    sys.path.insert(0, str(_SEAHAWK_ROOT))


class AIModelReloadRequest(BaseModel):
    model_path: str | None = None


def _upstream_error(
    response: httpx.Response,
    payload: object,
    *,
    default_code: int = ErrorCode.AI_SERVICE_UNAVAILABLE,
) -> ApiResponse:
    """Translate a controlled upstream error without forwarding arbitrary fields."""
    body = payload if isinstance(payload, dict) else {}
    raw_code = body.get("code")
    try:
        code = int(raw_code)
    except (TypeError, ValueError):
        code = default_code
    if code == 0:
        code = default_code
    message = str(body.get("message") or f"AI 推理服务异常（HTTP {response.status_code}）")
    raw_data = body.get("data")
    data = sanitize_ai_health(raw_data) if isinstance(raw_data, dict) else None
    return ApiResponse.fail(code=code, message=message, data=data)


# ----------------------------------------------------------------------
# 智能体（Agent）目录 —— 把平台的核心能力包装成「智能体」展示。
# 每个智能体对应一个真实服务模块，不是空壳：
#   识别 → edge/detector + 时序校验
#   调度 → services/dispatch
#   分析 → services/report + stats
#   巡检 → devices 心跳 + robots 状态
#   告警 → services/notify + ws 推送
#   审计 → services/audit
# ----------------------------------------------------------------------
AGENTS: list[dict] = [
    {
        "id": "vision",
        "name": "识别智能体",
        "codename": "灵眸·视",
        "glyph": "视",
        "role": "海漂垃圾识别",
        "status": "running",
        "capabilities": ["OpenCV 检测", "时序校验", "四事件类别", "反光抑制"],
        "description": "把摄像头画面变成结构化事件：OpenCV 通道输出泡沫、塑胶、渔具、其他四类；独立 ONNX 当前原生单类 litter，受控映射为 other 并强制人工复核，未知类别整批拒绝。时序误报抑制率约 76%（被过滤检测数 / 输入检测数），不代表识别精度，也不能外推为现场精度。",
    },
    {
        "id": "dispatch",
        "name": "调度智能体",
        "codename": "灵眸·策",
        "glyph": "策",
        "role": "派单调度",
        "status": "running",
        "capabilities": ["五步筛选", "就近派单", "类别加权", "ACK 超时换车"],
        "description": "事件到工单的决策中枢：在线/电量/仓容过滤 → KNN 就近 → 同类别顺路加权 → 下发 → 超时换车重派。",
    },
    {
        "id": "analyst",
        "name": "数据分析智能体",
        "codename": "灵眸·析",
        "glyph": "析",
        "role": "治理数据分析",
        "status": "running",
        "capabilities": ["每日聚合", "热力图", "量化报表", "乡镇归属"],
        "description": "把明细数据沉淀成日报表：事件/工单按乡镇与类别聚合，热力图呈现空间分布，报表真实会涨。",
    },
    {
        "id": "patrol",
        "name": "巡检智能体",
        "codename": "灵眸·巡",
        "glyph": "巡",
        "role": "设备态势感知",
        "status": "running",
        "capabilities": ["心跳监测", "在线状态", "电量/仓容", "断网补传"],
        "description": "盯着每一台设备：心跳、电量、三仓占用，离线即标记，保障「感知」这第一环不掉线。",
    },
    {
        "id": "alert",
        "name": "告警智能体",
        "codename": "灵眸·警",
        "glyph": "警",
        "role": "告警外发",
        "status": "running",
        "capabilities": ["企业微信推送", "站内通知", "大屏滚动", "@到人"],
        "description": "高优先级事件不只在大屏滚：异步推送到企业微信机器人、站内通知铃铛，告警真正到人。",
    },
    {
        "id": "audit",
        "name": "审计智能体",
        "codename": "灵眸·印",
        "glyph": "印",
        "role": "操作审计",
        "status": "running",
        "capabilities": ["操作留痕", "谁改了什么", "管理员回溯"],
        "description": "谁在何时对什么做了什么，全部落审计日志，政务交付的可追溯性闭环。",
    },
]


@router.get("/agents", summary="智能体列表")
async def list_agents(_user: CurrentUser = Depends(require_authenticated)):
    """返回平台全部智能体的定义与真实运行时状态（前端智能体页展示）。

    能力目录与运行实例是两个概念：这些条目描述平台已实现的能力，
    `status` 则来自进程内 Agent Runtime 的真实快照。无活跃运行时
    显示 idle，不能用硬编码 running 把「有代码」冒充「正在执行」。
    """
    try:
        from app.api.v1.agents import get_agent_runtime

        runtime_status = get_agent_runtime().status()
        status = runtime_status.state
    except Exception:  # noqa: BLE001
        status = "unavailable"

    return ApiResponse.ok([{**agent, "status": status} for agent in AGENTS])


@router.get("/model-status", summary="在线 ONNX 模型状态")
async def model_status(_user: CurrentUser = Depends(require_authenticated)):
    """代理独立推理服务的真实健康状态，供前端区分 real/stub/unavailable。"""
    url = f"{settings.ai_service_url.rstrip('/')}/infer/health"
    unavailable = {
        "status": "unavailable",
        "mode": "unavailable",
        "reason": "无法连接 AI 推理服务",
        "reachable": False,
        "http_status": None,
    }
    try:
        async with httpx.AsyncClient(timeout=settings.ai_timeout_seconds, trust_env=False) as client:
            response = await client.get(url)
    except (httpx.HTTPError, OSError) as exc:
        import logging

        logging.getLogger(__name__).warning(
            "AI service health probe failed: %s: %s",
            type(exc).__name__,
            exc,
        )
        unavailable["reason"] = "无法连接 AI 推理服务"
        return ApiResponse.fail(
            code=ErrorCode.AI_SERVICE_UNAVAILABLE,
            message=unavailable["reason"],
            data=unavailable,
        )

    try:
        payload = response.json()
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        unavailable.update(
            reason=f"AI 推理服务返回了不可解析的响应（HTTP {response.status_code}）",
            http_status=response.status_code,
        )
        return ApiResponse.fail(
            code=ErrorCode.AI_SERVICE_UNAVAILABLE,
            message=unavailable["reason"],
            data=unavailable,
        )

    sanitized = sanitize_ai_health(payload, include_proxy_fields=True)
    sanitized.update(reachable=True, http_status=response.status_code)

    # 503 是有意义的模型不可用状态，仍需把契约内状态交给前端展示。
    if response.status_code != 503 and response.status_code >= 400:
        return ApiResponse.fail(
            code=ErrorCode.AI_SERVICE_UNAVAILABLE,
            message=f"AI 推理服务异常（HTTP {response.status_code}）",
            data=sanitized,
        )

    return ApiResponse.ok(sanitized)


@router.post("/analyze-image", summary="图片分析（OpenCV 检测）")
async def analyze_image(
    file: UploadFile = File(...),
    _user: CurrentUser = Depends(require_operator),
):
    """上传图片 → OpenCV 检测 → 返回检测结果（类别/置信度/框）。

    图片解码失败、无检测框都正常返回（不抛异常），前端据此展示。

    依赖说明（线上踩过的坑）：本接口需要 cv2 + numpy，以及仓库根的 edge/ 包。
    两者都不在 backend 镜像的默认构建范围内 —— 依赖装在
    backend/requirements.txt，edge/ 由 docker-compose 只读挂载到容器内的 /edge。
    缺任一项都会 ImportError。这里显式接住并返回可读的业务错误，
    而不是让异常穿出去变成「服务器内部错误」——
    否则线上只会看到一个 500 和一个 trace_id，完全不知道是缺件。
    """
    try:
        from edge.detector.detector import CLASS_NAMES, CvDetector

        import cv2
        import numpy as np
    except ImportError as exc:  # noqa: BLE001
        return ApiResponse.fail(
            code=ErrorCode.AI_SERVICE_UNAVAILABLE,
            message=(
                f"图片检测组件不可用（{exc}）：请确认镜像已安装 opencv/numpy，"
                "且 edge/ 已挂载到容器"
            ),
        )

    try:
        data, _media_type = await read_validated_image(file)
    except ImageUploadError as exc:
        return ApiResponse.fail(code=exc.code, message=exc.message)

    nparr = np.frombuffer(data, np.uint8)
    img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    if img is None:
        return ApiResponse.fail(
            code=4001,
            message="无法解析图片，请上传 jpg/png/webp 格式",
        )

    # 检测是 CPU 密集 + 同步，放线程池执行，避免阻塞事件循环
    # （与 services/assistant/tools.py 的 image.analyze 保持同一处理方式）
    detector = CvDetector()
    detections = await asyncio.to_thread(detector.detect, img)

    return ApiResponse.ok(
        {
            "detections": detections,
            "count": len(detections),
            "width": int(img.shape[1]),
            "height": int(img.shape[0]),
            "classes": CLASS_NAMES,
            "engine": "opencv",
        }
    )


@router.post("/detect", summary="图片分析（受控 ONNX 推理代理）")
async def detect_onnx(
    file: UploadFile = File(...),
    _user: CurrentUser = Depends(require_operator),
):
    """代理独立 ONNX 服务，并把原生类别映射到平台业务类别。

    `litter -> other` 属于审核规则，不是识别精度结论；该映射始终携带
    `review_required=true`。任何未知原生类别都会整批失败，不能静默丢弃
    或冒充 `other` 后直接进入派单链路。
    """
    try:
        content, media_type = await read_validated_image(file)
    except ImageUploadError as exc:
        return ApiResponse.fail(code=exc.code, message=exc.message)

    url = f"{settings.ai_service_url.rstrip('/')}/infer/detect"
    filename = Path(file.filename or "evidence").name
    try:
        async with httpx.AsyncClient(
            timeout=settings.ai_inference_timeout_seconds,
            trust_env=False,
        ) as client:
            response = await client.post(
                url,
                files={"file": (filename, content, media_type)},
            )
    except (httpx.HTTPError, OSError) as exc:
        import logging

        logging.getLogger(__name__).warning(
            "AI detect proxy failed: %s: %s",
            type(exc).__name__,
            exc,
        )
        return ApiResponse.fail(
            code=ErrorCode.AI_SERVICE_UNAVAILABLE,
            message="无法连接 AI 推理服务",
        )

    try:
        payload = response.json()
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        return ApiResponse.fail(
            code=ErrorCode.AI_SERVICE_UNAVAILABLE,
            message=f"AI 推理服务返回了不可解析的响应（HTTP {response.status_code}）",
        )
    if response.status_code >= 400 or payload.get("code") != 0:
        return _upstream_error(response, payload)

    raw_data = payload.get("data")
    if not isinstance(raw_data, dict):
        return ApiResponse.fail(
            code=ErrorCode.AI_INFERENCE_FAILED,
            message="AI 推理服务返回的数据不符合契约",
        )

    raw_detections = raw_data.get("detections")
    if not isinstance(raw_detections, list):
        return ApiResponse.fail(
            code=ErrorCode.AI_INFERENCE_FAILED,
            message="AI 推理服务缺少 detections 数组",
        )

    detections: list[dict] = []
    try:
        for item in raw_detections:
            if not isinstance(item, dict):
                raise ValueError("detection must be an object")
            native_class = str(item.get("class") or "").strip()
            mapping = map_model_class(native_class)
            bbox = item.get("bbox")
            if (
                not isinstance(bbox, list)
                or len(bbox) != 4
                or not all(isinstance(value, (int, float)) for value in bbox)
            ):
                raise ValueError("bbox must be four numeric values")
            x1, y1, x2, y2 = (float(value) for value in bbox)
            if not (0 <= x1 < x2 and 0 <= y1 < y2):
                raise ValueError("bbox must be ordered and non-negative")
            confidence = float(item.get("confidence"))
            if not 0 <= confidence <= 1:
                raise ValueError("confidence out of range")
            detection = {
                "class": mapping.main_class,
                "model_class": mapping.model_class,
                "main_class": mapping.main_class,
                "confidence": round(confidence, 4),
                "bbox": [int(x1), int(y1), int(x2), int(y2)],
                "class_mapping_rule": mapping.rule,
                "class_mapping_version": mapping.version,
                "review_required": mapping.review_required,
            }
            if isinstance(item.get("simulated"), bool):
                detection["simulated"] = item["simulated"]
            detections.append(detection)
    except (ModelClassMappingError, TypeError, ValueError) as exc:
        return ApiResponse.fail(
            code=ErrorCode.AI_INFERENCE_FAILED,
            message=f"模型输出未通过类别或坐标契约校验：{exc}",
        )

    top = detections[0] if detections else None
    class_counts: dict[str, int] = {}
    for item in detections:
        class_counts[item["class"]] = class_counts.get(item["class"], 0) + 1
    aggregate = {
        "main_class": top["main_class"] if top else None,
        "model_class": top["model_class"] if top else None,
        "count": len(detections),
        "max_confidence": max(
            (item["confidence"] for item in detections),
            default=0.0,
        ),
        "class_counts": class_counts,
        "review_required": any(item["review_required"] for item in detections),
    }
    return ApiResponse.ok(
        {
            "detections": detections,
            "aggregate": aggregate,
            "engine": "onnx",
            "mode": str(raw_data.get("mode") or "unavailable"),
            "simulated": bool(raw_data.get("simulated")),
            "sha256": str(raw_data.get("sha256") or ""),
            "backend": str(raw_data.get("backend") or ""),
            "elapsed_ms": raw_data.get("elapsed_ms"),
            "model_version": str(raw_data.get("model_version") or ""),
            "model_id": str(raw_data.get("model_id") or ""),
            "class_mapping_version": CLASS_MAPPING_VERSION,
            "review_required": aggregate["review_required"],
        }
    )


@router.post("/model/reload", summary="受控热加载 ONNX 模型")
async def reload_onnx_model(
    payload: AIModelReloadRequest,
    _user: CurrentUser = Depends(require_operator),
):
    """仅供运维使用的受控热加载；控制令牌只保存在服务端。"""
    if not settings.ai_reload_token.strip():
        return ApiResponse.fail(
            code=ErrorCode.AI_SERVICE_UNAVAILABLE,
            message="AI 热加载控制令牌未配置",
        )

    url = f"{settings.ai_service_url.rstrip('/')}/infer/reload"
    form = {"model_path": payload.model_path} if payload.model_path else {}
    try:
        async with httpx.AsyncClient(
            timeout=settings.ai_inference_timeout_seconds,
            trust_env=False,
        ) as client:
            response = await client.post(
                url,
                data=form,
                headers={"X-AI-Control-Token": settings.ai_reload_token},
            )
    except (httpx.HTTPError, OSError) as exc:
        import logging

        logging.getLogger(__name__).warning(
            "AI reload proxy failed: %s: %s",
            type(exc).__name__,
            exc,
        )
        return ApiResponse.fail(
            code=ErrorCode.AI_SERVICE_UNAVAILABLE,
            message="无法连接 AI 推理服务",
        )

    try:
        upstream = response.json()
    except ValueError:
        upstream = None
    if not isinstance(upstream, dict):
        return ApiResponse.fail(
            code=ErrorCode.AI_SERVICE_UNAVAILABLE,
            message=f"AI 热加载响应不可解析（HTTP {response.status_code}）",
        )
    if response.status_code >= 400 or upstream.get("code") != 0:
        return _upstream_error(response, upstream)

    raw_data = upstream.get("data")
    data = sanitize_ai_health(raw_data) if isinstance(raw_data, dict) else {}
    return ApiResponse.ok(data, message=str(upstream.get("message") or "模型已重载"))
