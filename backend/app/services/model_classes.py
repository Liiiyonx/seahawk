"""模型原生类别到平台业务类别的受控映射。

模型输出与业务枚举不是同一个契约。未知类别不能静默回退到 ``other``，
否则模型升级、清单错配或类别污染都会绕过人工复核直接进入派单链路。
"""

from __future__ import annotations

from dataclasses import dataclass

from app.models.event import WasteClass

CLASS_MAPPING_VERSION = "1"


class ModelClassMappingError(ValueError):
    """模型类别不在已审核映射表中。"""


@dataclass(frozen=True, slots=True)
class ClassMapping:
    model_class: str
    main_class: str
    rule: str
    version: str
    review_required: bool


_IDENTITY_CLASSES = {
    WasteClass.FOAM,
    WasteClass.PLASTIC,
    WasteClass.FISHING_GEAR,
    WasteClass.OTHER,
}

_MAPPINGS: dict[str, ClassMapping] = {
    **{
        name: ClassMapping(
            model_class=name,
            main_class=name,
            rule=f"{name}_identity",
            version=CLASS_MAPPING_VERSION,
            review_required=False,
        )
        for name in _IDENTITY_CLASSES
    },
    "litter": ClassMapping(
        model_class="litter",
        main_class=WasteClass.OTHER,
        rule="litter_to_other_review_required",
        version=CLASS_MAPPING_VERSION,
        review_required=True,
    ),
}


def map_model_class(model_class: str) -> ClassMapping:
    """返回审核过的映射；未知类别 fail closed。"""
    normalized = str(model_class or "").strip()
    mapping = _MAPPINGS.get(normalized)
    if mapping is None:
        supported = ", ".join(sorted(_MAPPINGS))
        raise ModelClassMappingError(
            f"不支持的模型类别 {normalized!r}；只允许：{supported}"
        )
    return mapping


def supported_model_classes() -> tuple[str, ...]:
    """返回当前映射规则覆盖的模型原生类别。"""
    return tuple(sorted(_MAPPINGS))
