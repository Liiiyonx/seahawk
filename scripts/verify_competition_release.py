#!/usr/bin/env python3
"""Verify the competition ZIP without extracting it."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

EXPECTED_MODEL_SHA256 = "1e737054e2208d9999c21ca5411e63f74712f7a10f6388245065ca61f2a9176d"
EXPECTED_GRASP_MODEL_SHA256 = "4f35812c6a2df0fa9806e9e149c6b887c06c1534b55e456f7490dc809c8f7eaf"
REQUIRED = {
    "seasight/backend/app/main.py",
    "seasight/frontend/package-lock.json",
    "seasight/miniprogram/src/api/http.js",
    "seasight/integrations/nexent/mcp_server/server.py",
    "seasight/ml/models/best.onnx",
    "seasight/ml/models/model_manifest.json",
    "seasight/ml/models/class_mapping.json",
    "seasight/ml/models/MODEL_CARD.md",
    "seasight/edge/grasp/models/active/best.onnx",
    "seasight/artifacts/standard-clauses/ecological_environment_code_2026.json",
    "seasight/docs/aquaculture-field-pilot.md",
    "seasight/docker-compose.yml",
    "seasight/docker-compose.demo.yml",
    "seasight/.env.example",
    "seasight/README.md",
    "seasight/THIRD_PARTY_NOTICES.md",
    "seasight/RELEASE_NOTES.md",
    "seasight/RELEASE_MANIFEST.json",
    "seasight/SHA256SUMS.txt",
    "seasight/scripts/build_frozen_retrieval_snapshot.py",
    "seasight/scripts/noaa_data_quality_acceptance.py",
    "seasight/scripts/test_noaa_data_quality_acceptance.py",
    "seasight/scripts/rnx11_full_acceptance.py",
    "seasight/scripts/rnx11_auto_acceptance.py",
    "seasight/scripts/rnx11_ws_retry_loop.py",
    "seasight/scripts/rnx08_hosted_qa_run.py",
    "seasight/ml/scripts/evaluate_public_litter.py",
    "seasight/ml/datasets/manifests_public/test_floatwaste_2024.yaml",
    "seasight/artifacts/knowledge-retrieval-eval/frozen_corpus_27_20261025.json",
    "seasight/artifacts/knowledge-retrieval-eval/frozen_corpus_27_20261025.provenance.json",
    "seasight/artifacts/knowledge-retrieval-eval/production_calibration_306.rank_documents.json",
    "seasight/papers/pakdd2027/artifact_anon.zip",
    "seasight/papers/pakdd2027/artifact_anon/artifacts/db_dump/assets.json",
    "seasight/papers/pakdd2027/artifact_anon/artifacts/db_dump/versions.json",
    "seasight/papers/pakdd2027/artifact_anon/artifacts/db_dump/nodes.json",
    "seasight/papers/pakdd2027/artifact_anon/artifacts/db_dump/relations.json",
    "seasight/papers/pakdd2027/artifact_anon/scripts/build_retrieval_benchmark.py",
    "seasight/artifacts/open-data-eval/corpus/manifest.json",
    "seasight/artifacts/open-data-eval/corpus/extra_sources.json",
    "seasight/artifacts/real-industry-data/knowledge-e2e-trace.json",
}
SECRET_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{12,}\b"),
    re.compile(r"Bearer\s+[A-Za-z0-9._-]{24,}"),
    re.compile(r"BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY"),
)
TEXT_SUFFIXES = {".py", ".js", ".mjs", ".cjs", ".vue", ".ts", ".json", ".yaml", ".yml", ".md", ".txt", ".toml", ".ini", ".cfg", ".html", ".css", ".scss", ".sql", ".sh", ".ps1", ".conf", ".csv"}


class VerificationError(RuntimeError):
    pass


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def verify(zip_path: Path) -> dict[str, object]:
    errors: list[str] = []
    sidecar = zip_path.with_suffix(zip_path.suffix + ".sha256")
    if sidecar.is_file():
        expected_zip_sha = sidecar.read_text(encoding="utf-8").split()[0]
        if digest(zip_path.read_bytes()) != expected_zip_sha:
            errors.append("external ZIP SHA-256 mismatch")
    with zipfile.ZipFile(zip_path) as archive:
        infos = archive.infolist()
        names = [info.filename for info in infos if not info.is_dir()]
        if len(names) != len(set(names)):
            errors.append("duplicate ZIP members")
        for name in names:
            path = PurePosixPath(name)
            if path.is_absolute() or ".." in path.parts or "\\" in name:
                errors.append(f"unsafe path: {name}")
            if any(part in {"node_modules", ".git", ".venv", "__pycache__", ".demo", "dist"} for part in path.parts):
                errors.append(f"excluded directory: {name}")
            if path.name in {".env", ".env.local", ".env.production", "admin-storage.json", "viewer-storage.json"}:
                errors.append(f"excluded file: {name}")
        missing = sorted(REQUIRED - set(names))
        if missing:
            errors.append("missing required: " + ", ".join(missing))
        bad_crc = archive.testzip()
        if bad_crc:
            errors.append(f"CRC failure: {bad_crc}")

        payload: dict[str, bytes] = {}
        if "seasight/RELEASE_MANIFEST.json" in names:
            manifest = json.loads(archive.read("seasight/RELEASE_MANIFEST.json"))
            payload = {name: archive.read(name) for name in names}
            for record in manifest.get("files", []):
                name = f"seasight/{record['path']}"
                if name not in payload:
                    errors.append(f"manifest missing member: {name}")
                elif len(payload[name]) != record["size_bytes"] or digest(payload[name]) != record["sha256"]:
                    errors.append(f"manifest hash mismatch: {name}")
            expected_count = len(manifest.get("files", [])) + 2
            if len(names) != expected_count:
                errors.append(f"file count mismatch: zip={len(names)} expected={expected_count}")
            if manifest.get("privacy_scan", {}).get("status") != "passed":
                errors.append("manifest privacy scan not passed")

        if "seasight/SHA256SUMS.txt" in names:
            sums: dict[str, str] = {}
            for line in archive.read("seasight/SHA256SUMS.txt").decode("utf-8").splitlines():
                expected, name = line.split("  ", 1)
                sums[name] = expected
            if set(sums) != set(names) - {"seasight/SHA256SUMS.txt"}:
                errors.append("SHA256SUMS coverage mismatch")
            for name, expected in sums.items():
                if name not in payload:
                    payload[name] = archive.read(name)
                if digest(payload[name]) != expected:
                    errors.append(f"SHA256SUMS mismatch: {name}")

        model_name = "seasight/ml/models/best.onnx"
        if model_name in names:
            model_data = payload.get(model_name) or archive.read(model_name)
            if digest(model_data) != EXPECTED_MODEL_SHA256:
                errors.append("model SHA-256 mismatch")
        if "seasight/ml/models/model_manifest.json" in names:
            model_manifest = json.loads(archive.read("seasight/ml/models/model_manifest.json"))
            if model_manifest.get("artifact", {}).get("sha256") != EXPECTED_MODEL_SHA256:
                errors.append("model manifest SHA-256 mismatch")
        grasp_name = "seasight/edge/grasp/models/active/best.onnx"
        if grasp_name in names:
            grasp_data = payload.get(grasp_name) or archive.read(grasp_name)
            if digest(grasp_data) != EXPECTED_GRASP_MODEL_SHA256:
                errors.append("grasp model SHA-256 mismatch")
        if "seasight/ml/models/class_mapping.json" in names:
            mapping = json.loads(archive.read("seasight/ml/models/class_mapping.json"))
            rules = mapping.get("rules", [])
            if mapping.get("unknown_class_policy") != "fail_closed" or len(rules) != 1:
                errors.append("class mapping contract mismatch")
            elif rules[0].get("model_class") != "litter" or rules[0].get("contract_class") != "other" or rules[0].get("review_required") is not True:
                errors.append("class mapping contract mismatch")

        for name in names:
            if PurePosixPath(name).suffix.lower() not in TEXT_SUFFIXES:
                continue
            text = payload.get(name, b"").decode("utf-8", errors="replace")
            if any(pattern.search(text) for pattern in SECRET_PATTERNS):
                errors.append(f"secret pattern: {name}")
            if re.search(r"(?:C:\\Users|C:/Users)/[^\\/<]", text):
                errors.append(f"local path residue: {name}")
            if "18259099729" in text:
                errors.append(f"team contact residue: {name}")
            if "operator_account:" in text and "<REDACTED_OPERATOR_ACCOUNT>" not in text:
                errors.append(f"operator account residue: {name}")

    if errors:
        raise VerificationError("\n".join(errors[:80]))
    return {"status": "passed", "zip": str(zip_path), "file_count": len(names), "zip_sha256": digest(zip_path.read_bytes())}


def self_test(zip_path: Path) -> dict[str, str]:
    with tempfile.TemporaryDirectory(prefix="oceanus-release-selftest-") as temp:
        tampered = Path(temp) / "tampered.zip"
        with zipfile.ZipFile(zip_path) as source, zipfile.ZipFile(tampered, "w", zipfile.ZIP_DEFLATED) as target:
            for info in source.infolist():
                data = source.read(info.filename)
                if info.filename == "seasight/README.md":
                    data = data.replace(b"Oceanus", b"OceanuX", 1)
                target.writestr(info, data)
        try:
            verify(tampered)
        except VerificationError as exc:
            if "hash mismatch" not in str(exc):
                raise
            return {"status": "passed", "probe": "tampered README rejected by hash gate"}
        raise VerificationError("self-test failed: tampered ZIP was accepted")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--zip", required=True, type=Path)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    result = verify(args.zip.resolve())
    if args.self_test:
        result["self_test"] = self_test(args.zip.resolve())
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
