"""受控类别映射与随包映射清单的契约对账。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.model_classes import (
    CLASS_MAPPING_VERSION,
    ModelClassMappingError,
    map_model_class,
)


MANIFEST_PATH = (
    Path(__file__).resolve().parents[2] / "ml" / "models" / "class_mapping.json"
)


def _load_manifest() -> dict:
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


class TestClassMappingManifest:
    def test_manifest_versions_match_code(self) -> None:
        manifest = _load_manifest()

        assert manifest["schema_version"] == "1.0"
        assert manifest["mapping_version"] == CLASS_MAPPING_VERSION
        assert manifest["native_classes"] == ["litter"]

    def test_litter_rule_is_review_gated(self) -> None:
        manifest = _load_manifest()
        rule = next(
            item for item in manifest["rules"] if item["model_class"] == "litter"
        )
        mapping = map_model_class("litter")

        assert mapping.version == manifest["mapping_version"]
        assert mapping.main_class == rule["contract_class"]
        assert mapping.rule == rule["mapping_rule"]
        assert mapping.review_required is rule["review_required"] is True

    def test_identity_rules_match_code(self) -> None:
        manifest = _load_manifest()

        for item in manifest["identity_classes"]:
            mapping = map_model_class(item["model_class"])
            assert mapping.main_class == item["contract_class"]
            assert mapping.rule == item["mapping_rule"]
            assert mapping.review_required is item["review_required"] is False

    @pytest.mark.parametrize("unknown", ["", "oil", "unknown_future_class"])
    def test_unknown_class_fails_closed(self, unknown: str) -> None:
        with pytest.raises(ModelClassMappingError):
            map_model_class(unknown)
