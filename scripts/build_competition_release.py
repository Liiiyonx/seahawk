#!/usr/bin/env python3
"""Build a reproducible, sanitized competition source snapshot."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STAGE = ROOT / "dist" / "competition-release-20261125" / "seasight"
DEFAULT_ZIP = ROOT / "dist" / "competition-release-20261125" / "完整源码包_seasight_20261125.zip"

TREES = (
    "backend",
    "frontend",
    "edge",
    "integrations/nexent",
    "miniprogram",
    "deploy",
    "scripts",
    "ml/configs",
    "ml/scripts",
    "ml/tests",
    "ml/datasets/manifests",
    "ml/datasets/manifests_public",
    "ml/models",
    "verify/arm_chain_e2e",
)
ROOT_FILES = (
    ".env.example",
    ".env.production.example",
    ".gitignore",
    "LICENSE",
    "Makefile",
    "README.md",
    "THIRD_PARTY_NOTICES.md",
    "conftest.py",
    "pytest.ini",
    "docker-compose.yml",
    "docker-compose.prod.yml",
    "docker-compose.demo.yml",
    "frontend/package.json",
    "frontend/package-lock.json",
    "frontend/vite.config.js",
    "frontend/index.html",
    "frontend/nginx.conf",
    "frontend/eslint.config.js",
    "miniprogram/package.json",
    "miniprogram/package-lock.json",
    "miniprogram/vite.config.js",
)
DOC_FILES = (
    "docs/architecture.md",
    "docs/api.md",
    "docs/mqtt-topics.md",
    "docs/deployment.md",
    "docs/development.md",
    "docs/decisions.md",
    "docs/perception-data-protocol.md",
    "docs/device-interface.md",
    "docs/code-wiki",
    "docs/competitions/public-floatwaste-benchmark.md",
    "docs/competitions/standard-code-mapping.md",
    "docs/aquaculture-field-pilot.md",
)
RUNTIME_ASSETS = {
    "artifacts/standard-clauses/ecological_environment_code_2026.json":
        "artifacts/standard-clauses/ecological_environment_code_2026.json",
    "artifacts/knowledge-retrieval-eval/benchmark.json":
        "artifacts/knowledge-retrieval-eval/benchmark.json",
    "artifacts/knowledge-retrieval-eval/production_calibration_306.json":
        "artifacts/knowledge-retrieval-eval/production_calibration_306.json",
    "artifacts/knowledge-retrieval-eval/production_calibration_306_statistical_audit.json":
        "artifacts/knowledge-retrieval-eval/production_calibration_306_statistical_audit.json",
    "artifacts/knowledge-retrieval-eval/frozen_corpus_27_20261025.json":
        "artifacts/knowledge-retrieval-eval/frozen_corpus_27_20261025.json",
    "artifacts/knowledge-retrieval-eval/frozen_corpus_27_20261025.provenance.json":
        "artifacts/knowledge-retrieval-eval/frozen_corpus_27_20261025.provenance.json",
    "artifacts/knowledge-retrieval-eval/production_calibration_306.rank_documents.json":
        "artifacts/knowledge-retrieval-eval/production_calibration_306.rank_documents.json",
    "papers/pakdd2027/artifact_anon.zip":
        "papers/pakdd2027/artifact_anon.zip",
    "papers/pakdd2027/artifact_anon/artifacts/db_dump/assets.json":
        "papers/pakdd2027/artifact_anon/artifacts/db_dump/assets.json",
    "papers/pakdd2027/artifact_anon/artifacts/db_dump/versions.json":
        "papers/pakdd2027/artifact_anon/artifacts/db_dump/versions.json",
    "papers/pakdd2027/artifact_anon/artifacts/db_dump/nodes.json":
        "papers/pakdd2027/artifact_anon/artifacts/db_dump/nodes.json",
    "papers/pakdd2027/artifact_anon/artifacts/db_dump/relations.json":
        "papers/pakdd2027/artifact_anon/artifacts/db_dump/relations.json",
    "papers/pakdd2027/artifact_anon/scripts/build_retrieval_benchmark.py":
        "papers/pakdd2027/artifact_anon/scripts/build_retrieval_benchmark.py",
    "artifacts/open-data-eval/corpus/manifest.json":
        "artifacts/open-data-eval/corpus/manifest.json",
    "artifacts/open-data-eval/corpus/extra_sources.json":
        "artifacts/open-data-eval/corpus/extra_sources.json",
    "artifacts/real-industry-data/knowledge-e2e-trace.json":
        "artifacts/real-industry-data/knowledge-e2e-trace.json",
}
EXCLUDED_DIRS = {
    "__pycache__", "node_modules", ".git", ".venv", ".venv-analysis", ".venv-nexent",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", "dist", "dist-ssr", "build", "artifacts",
    "logs", "uploads", "data", "runs", "wandb", ".idea", ".vscode", ".work", "_work",
    "tmp", ".tmp", ".demo", "secrets", "public-release", "submission_build",
}
EXCLUDED_SUFFIXES = {
    ".pyc", ".pyo", ".so", ".log", ".sqlite3", ".db", ".zip", ".mp4", ".mov", ".avi",
    ".pt", ".pth", ".ckpt", ".weights", ".engine", ".rknn", ".tflite",
}
EXCLUDED_NAMES = {
    ".env", ".env.local", ".env.production", ".env.staging", "secrets.yaml",
    ".simulator_state.json", ".edge_state.json", "admin-storage.json", "viewer-storage.json",
    "simulation-admin-state.json", "selftest_result.txt", "selftest_events_result.txt",
}
SCRIPT_ALLOWED_PREFIXES = (
    "check_", "demo-", "selftest_", "validate_", "verify_competition_", "build_competition_",
    "ontology_", "open_data_", "knowledge_", "retrieval_", "run_retrieval_", "run_router_",
    "run_bm25_", "run_evidence_", "run_agent_", "run_seed_", "run_shadow_", "skill_migration_",
    "abstention_", "analyze_", "calibrate_", "compute_", "compare_", "dense_", "drift_",
    "eval_", "export_", "extension_", "fetch_public_", "fetch_noaa_", "fixed_", "growth_",
    "harvest_", "learned_", "modelarts_", "nexent_", "paraphrase_", "parse_multimodal_",
    "real_dataset_", "register_", "render_check_", "rerun_", "robustness_", "routing_",
    "simulation_", "smoke_", "title_", "ui_", "browser_", "approval_", "governance_",
    "mobile_", "agent_real_", "fault_", "preflight", "noaa_", "evaluate_",
)
SCRIPT_ALLOWED_EXACT = {
    "scripts/create_run_trace_table.sql", "scripts/demo-env.ps1", "scripts/demo-reset.ps1",
    "scripts/demo-smoke.ps1", "scripts/demo-up.ps1", "scripts/evidence_registry.py",
    "scripts/generate_emqx_bootstrap.py", "scripts/validate_onnx_service.ps1",
    "scripts/build_frozen_retrieval_snapshot.py",
    "scripts/test_noaa_data_quality_acceptance.py",
    "scripts/rnx11_full_acceptance.py",
    "scripts/rnx11_auto_acceptance.py",
    "scripts/rnx11_ws_retry_loop.py",
    "scripts/rnx08_hosted_qa_run.py",
    "ml/scripts/evaluate_public_litter.py",
}
TEXT_SUFFIXES = {
    ".py", ".js", ".mjs", ".cjs", ".vue", ".ts", ".tsx", ".json", ".yaml", ".yml",
    ".md", ".txt", ".toml", ".ini", ".cfg", ".example", ".html", ".css", ".scss",
    ".sql", ".sh", ".ps1", ".service", ".conf", ".csv",
}
SECRET_PATTERNS = (
    ("API key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{12,}\b")),
    ("Bearer literal", re.compile(r"Bearer\s+[A-Za-z0-9._-]{24,}")),
    ("Private key", re.compile(r"BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY")),
    ("Huawei AK/SK", re.compile(r"\b(?:ak|sk)_?(?:id|key)\s*[=:]\s*['\"]?[A-Za-z0-9]{16,}")),
)
REQUIRED = (
    "backend/app/main.py", "frontend/package.json", "frontend/package-lock.json",
    "miniprogram/src/api/http.js", "integrations/nexent/mcp_server/server.py",
    "ml/models/best.onnx", "ml/models/model_manifest.json", "ml/models/class_mapping.json",
    "docker-compose.yml", "docker-compose.demo.yml", ".env.example", "README.md",
    "scripts/build_frozen_retrieval_snapshot.py",
    "scripts/noaa_data_quality_acceptance.py",
    "scripts/test_noaa_data_quality_acceptance.py",
    "scripts/rnx11_full_acceptance.py",
    "scripts/rnx11_auto_acceptance.py",
    "scripts/rnx11_ws_retry_loop.py",
    "scripts/rnx08_hosted_qa_run.py",
    "ml/scripts/evaluate_public_litter.py",
    "ml/datasets/manifests_public/test_floatwaste_2024.yaml",
    *RUNTIME_ASSETS,
)
EXPECTED_MODEL_SHA256 = "1e737054e2208d9999c21ca5411e63f74712f7a10f6388245065ca61f2a9176d"
EXPECTED_GRASP_MODEL_SHA256 = "4f35812c6a2df0fa9806e9e149c6b887c06c1534b55e456f7490dc809c8f7eaf"


def git(*args: str) -> str:
    return subprocess.check_output(["git", "-C", str(ROOT), *args]).decode("utf-8", errors="replace").strip()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_excluded(path: Path) -> bool:
    rel = path.relative_to(ROOT)
    if rel.as_posix() in RUNTIME_ASSETS:
        return False
    if any(part in EXCLUDED_DIRS for part in rel.parts):
        return True
    if path.name in EXCLUDED_NAMES or path.name.startswith(".env.") and path.name not in {
        ".env.example", ".env.production.example"
    }:
        return True
    if path.suffix.lower() in EXCLUDED_SUFFIXES:
        return True
    if path.name.startswith("_probe_") or path.name.startswith("_patch_") or path.name.startswith("_apply_"):
        return True
    if rel.parts and rel.parts[0] == "scripts":
        name = path.name
        allowed = rel.as_posix() in SCRIPT_ALLOWED_EXACT or name.startswith(SCRIPT_ALLOWED_PREFIXES)
        if not allowed:
            return True
    if rel.as_posix().startswith("edge/grasp/models/versions/"):
        return True
    return False


def selected_files() -> list[Path]:
    selected: set[Path] = set()
    for tree in TREES:
        source = ROOT / tree
        if source.is_dir():
            selected.update(p for p in source.rglob("*") if p.is_file() and not is_excluded(p))
        elif source.is_file() and not is_excluded(source):
            selected.add(source)
    for rel in ROOT_FILES + DOC_FILES:
        source = ROOT / rel
        if source.is_file():
            selected.add(source)
        elif "/" not in rel:
            raise SystemExit(f"FAIL missing required root file: {rel}")
    for rel in RUNTIME_ASSETS:
        source = ROOT / rel
        if not source.is_file():
            raise SystemExit(f"FAIL missing required runtime asset: {rel}")
        selected.add(source)
    docs = ROOT / "docs" / "code-wiki"
    if docs.is_dir():
        selected.update(p for p in docs.rglob("*") if p.is_file() and not is_excluded(p))
    return sorted(selected, key=lambda p: p.relative_to(ROOT).as_posix())


def sanitize(rel: str, text: str) -> str:
    text = text.replace(r"C:\Users\Liii\Desktop\seahawk", ".")
    text = text.replace("C:/Users/Liii/Desktop/seahawk", ".")
    text = text.replace(r"C:\Users\Liii", "<USER_HOME>")
    text = text.replace("C:/Users/Liii", "<USER_HOME>")
    text = text.replace(r"D:\seahawk-work", "<TRAINING_WORKSPACE>")
    text = text.replace(r"D:\C_drive_archive_20260925", "<ARCHIVE_WORKSPACE>")
    text = text.replace("D:/C_drive_archive_20260925", "<ARCHIVE_WORKSPACE>")
    text = text.replace("18259099729", "<TEAM_CONTACT>")
    text = re.sub(r"(?m)^(\s*operator_account\s*:\s*).+$", r"\1<REDACTED_OPERATOR_ACCOUNT>", text)
    text = re.sub(
        r"(?i)\b(password|passwd|pwd)\s*([=:])\s*(['\"])[^'\"\s]{6,}(['\"])",
        r"\1\2\3<DEPLOYMENT-SECRET>\4", text,
    )
    return text


def copy_payload(stage: Path, files: list[Path]) -> None:
    for source in files:
        rel = source.relative_to(ROOT)
        target = stage / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.suffix.lower() in TEXT_SUFFIXES:
            text = source.read_text(encoding="utf-8", errors="strict")
            target.write_text(sanitize(rel.as_posix(), text), encoding="utf-8", newline="\n")
        else:
            shutil.copy2(source, target)


def scan(stage: Path) -> list[str]:
    hits: list[str] = []
    for path in stage.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        rel = path.relative_to(stage).as_posix()
        for label, pattern in SECRET_PATTERNS:
            if pattern.search(text):
                hits.append(f"{rel}: {label}")
        if re.search(r"(?:C:\\Users|C:/Users|D:\\C_drive_archive|D:/C_drive_archive)/[^\\/<]", text) or "operator_account:" in text and "<REDACTED_OPERATOR_ACCOUNT>" not in text:
            hits.append(f"{rel}: local identity residue")
        if "18259099729" in text:
            hits.append(f"{rel}: team contact residue")
    return hits


def file_records(stage: Path, exclude: set[str] | None = None) -> list[dict[str, object]]:
    exclude = exclude or set()
    records = []
    for path in sorted(stage.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(stage).as_posix()
        if rel in exclude:
            continue
        records.append({"path": rel, "size_bytes": path.stat().st_size, "sha256": sha256(path)})
    return records


def tree_hash(records: list[dict[str, object]]) -> str:
    payload = "".join(f"{r['path']}\0{r['sha256']}\n" for r in records)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def write_release_docs(stage: Path, metadata: dict[str, object]) -> None:
    notes = f"""# Oceanus 竞赛可复现源码快照

- 构建时间：{metadata['built_at_utc']}
- Git HEAD：`{metadata['git']['head']}`
- 分支：`{metadata['git']['branch']}`
- 工作树状态：`dirty={metadata['git']['dirty']}`（本快照按文件内容冻结，不冒充 clean release commit）
- 模型 SHA-256：`{EXPECTED_MODEL_SHA256}`

## 启动

```bash
cp .env.example .env
docker compose up -d
make db-init
make migrate-stamp
```

前端开发入口为 `http://localhost:5173`。演示编排使用：

```bash
# 先按 scripts/demo-env.ps1 生成本机 .demo 配置
docker compose -f docker-compose.yml -f docker-compose.demo.yml --profile prod up -d --build
```

## 验证

```bash
make check
make test-edge
make test
npm --prefix frontend run lint
npm --prefix frontend run build
npm --prefix miniprogram run build:h5
python scripts/verify_competition_release.py --zip <源码包路径>
```

## 边界

- `best.onnx` 原生类别只有 `litter`，按版本化规则映射为 `other` 且强制人工复核；不代表四类原生识别。模型卡见 `ml/models/MODEL_CARD.md`。
- 第三方代码、模型、数据与商标不自动适用项目 MIT 许可，见 `THIRD_PARTY_NOTICES.md`。
- 公开数据集指标不是连江现场或真实设备精度。
- 托管平台、现场试点和外部业务验收证据不在源码包中，不得由本包推定已完成。
- 上游 YOLO11/Ultralytics 默认许可涉及 AGPL-3.0，正式分发或商用前须完成许可复核。
- 打包时仅对本机路径、团队联系电话、平台账号和演示口令做确定性脱敏；变换规则见 `RELEASE_SANITIZATION.md`。
"""
    (stage / "RELEASE_NOTES.md").write_text(notes, encoding="utf-8")
    (stage / "RELEASE_SANITIZATION.md").write_text(
        "# 发布脱敏规则\n\n"
        "仅作用于打包副本，不修改工作树原文件：\n\n"
        "1. 本机仓库路径替换为 `.`；训练工作区与归档工作区替换为对应脱敏标记。\n"
        "2. 团队联系电话替换为 `<TEAM_CONTACT>`。\n"
        "3. `operator_account` 值替换为 `<REDACTED_OPERATOR_ACCOUNT>`。\n"
        "4. 长度至少 6 位的演示口令赋值替换为 `<DEPLOYMENT-SECRET>`。\n"
        "5. API Key、Bearer Token、私钥和 AK/SK 命中时构建失败，不自动放行。\n",
        encoding="utf-8",
    )


def build(stage: Path, zip_path: Path) -> dict[str, object]:
    files = selected_files()
    missing = [rel for rel in REQUIRED if not (ROOT / rel).is_file()]
    if missing:
        raise SystemExit("FAIL missing required files:\n" + "\n".join(missing))
    selected_rel = {path.relative_to(ROOT).as_posix() for path in files}
    omitted = [rel for rel in REQUIRED if rel not in selected_rel]
    if omitted:
        raise SystemExit("FAIL required files excluded from snapshot:\n" + "\n".join(omitted))
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    copy_payload(stage, files)

    model = stage / "ml/models/best.onnx"
    if sha256(model) != EXPECTED_MODEL_SHA256:
        raise SystemExit("FAIL model SHA-256 mismatch")
    model_manifest = json.loads((stage / "ml/models/model_manifest.json").read_text(encoding="utf-8"))
    if model_manifest["artifact"]["sha256"] != EXPECTED_MODEL_SHA256:
        raise SystemExit("FAIL model manifest SHA-256 mismatch")
    grasp_model = stage / "edge/grasp/models/active/best.onnx"
    if not grasp_model.is_file() or sha256(grasp_model) != EXPECTED_GRASP_MODEL_SHA256:
        raise SystemExit("FAIL grasp model SHA-256 mismatch")

    source_records = [
        {"path": path.relative_to(ROOT).as_posix(), "sha256": sha256(path)}
        for path in files
    ]
    metadata: dict[str, object] = {
        "schema_version": "1.0",
        "release_id": "oceanus-competition-20261125",
        "built_at_utc": datetime.now(timezone.utc).isoformat(),
        "git": {
            "head": git("rev-parse", "HEAD"),
            "branch": git("branch", "--show-current"),
            "tracking": git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"),
            "dirty": bool(git("status", "--porcelain")),
        },
        "model": {"path": "ml/models/best.onnx", "sha256": EXPECTED_MODEL_SHA256},
        "grasp_model": {"path": "edge/grasp/models/active/best.onnx", "sha256": EXPECTED_GRASP_MODEL_SHA256},
        "source_content_tree_sha256": tree_hash(source_records),
        "source_file_count": len(source_records),
        "claim_boundary": "工作树内容快照；不是 clean release commit，不包含托管或现场验收结论。",
        "file_count": 0,
        "content_tree_sha256": "PENDING",
    }
    write_release_docs(stage, metadata)
    hits = scan(stage)
    if hits:
        raise SystemExit("FAIL privacy/secret scan:\n" + "\n".join(hits[:40]))
    records = file_records(stage)
    metadata.update({
        "file_count": len(records),
        "content_tree_sha256": tree_hash(records),
        "files": records,
        "privacy_scan": {"status": "passed", "hits": []},
    })
    (stage / "RELEASE_MANIFEST.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    sums = file_records(stage, exclude={"SHA256SUMS.txt"})
    (stage / "SHA256SUMS.txt").write_text(
        "".join(f"{r['sha256']}  seasight/{r['path']}\n" for r in sums), encoding="utf-8"
    )

    zip_path.parent.mkdir(parents=True, exist_ok=True)
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(stage.rglob("*")):
            if path.is_file():
                archive.write(path, (Path("seasight") / path.relative_to(stage)).as_posix())
    zip_sha = sha256(zip_path)
    zip_path.with_suffix(zip_path.suffix + ".sha256").write_text(f"{zip_sha}  {zip_path.name}\n", encoding="utf-8")
    return {
        "zip": str(zip_path), "zip_size_bytes": zip_path.stat().st_size, "zip_sha256": zip_sha,
        "file_count": metadata["file_count"], "content_tree_sha256": metadata["content_tree_sha256"],
        "stage": str(stage),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", type=Path, default=DEFAULT_STAGE)
    parser.add_argument("--zip", dest="zip_path", type=Path, default=DEFAULT_ZIP)
    args = parser.parse_args()
    result = build(args.stage.resolve(), args.zip_path.resolve())
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
