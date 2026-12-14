from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DUMP = ROOT / "papers/pakdd2027/artifact_anon/artifacts/db_dump"
ARCHIVE = ROOT / "papers/pakdd2027/artifact_anon.zip"
BENCHMARK = ROOT / "artifacts/knowledge-retrieval-eval/benchmark.json"
MANIFEST = ROOT / "artifacts/open-data-eval/corpus/manifest.json"
EXTRA = ROOT / "artifacts/open-data-eval/corpus/extra_sources.json"
DEMO_SQL = ROOT / "backend/db/init/03_seed_knowledge_demo.sql"
NOAA_TRACE = ROOT / "artifacts/real-industry-data/knowledge-e2e-trace.json"
DEFAULT_OUT = ROOT / "artifacts/knowledge-retrieval-eval/frozen_corpus_27_20261025.json"
DEFAULT_PROVENANCE = ROOT / "artifacts/knowledge-retrieval-eval/frozen_corpus_27_20261025.provenance.json"
DUMP_NAMES = ("assets.json", "versions.json", "nodes.json", "relations.json")


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def source_record(path: Path) -> dict[str, Any]:
    payload = path.read_bytes()
    return {"path": path.relative_to(ROOT).as_posix(), "sha256": sha256_bytes(payload), "bytes": len(payload)}


def split_sql_items(text: str, separator: str = ",") -> list[str]:
    items: list[str] = []
    start = 0
    depth = 0
    quoted = False
    index = 0
    while index < len(text):
        char = text[index]
        if char == "'":
            if quoted and index + 1 < len(text) and text[index + 1] == "'":
                index += 2
                continue
            quoted = not quoted
        elif not quoted:
            if char in "([{":
                depth += 1
            elif char in ")]}":
                depth -= 1
            elif char == separator and depth == 0:
                items.append(text[start:index].strip())
                start = index + 1
        index += 1
    if quoted or depth != 0:
        raise ValueError("unbalanced SQL item structure")
    items.append(text[start:].strip())
    return items


def sql_value(value: str) -> Any:
    value = value.strip()
    if value.upper() == "NULL":
        return None
    if value.startswith("'") and value.endswith("'"):
        return value[1:-1].replace("''", "'")
    if re.fullmatch(r"\d+", value):
        return int(value)
    cast = re.fullmatch(r"(.+?)\s*::\s*jsonb", value, re.DOTALL)
    if cast:
        return json.loads(sql_value(cast.group(1)))
    return value


def demo_metadata(sql: str) -> dict[str, dict[str, Any]]:
    match = re.search(
        r"INSERT INTO t_knowledge_asset\s*\((.*?)\)\s*VALUES\s*(.*?)ON CONFLICT \(asset_id\)",
        sql,
        re.DOTALL,
    )
    if not match:
        raise ValueError("demo asset INSERT anchor missing")
    columns = [column.strip() for column in split_sql_items(match.group(1))]
    body = match.group(2).strip()
    records: dict[str, dict[str, Any]] = {}
    index = 0
    while index < len(body):
        if body[index] != "(":
            raise ValueError("demo asset tuple missing")
        start = index + 1
        index = start
        depth = 1
        quoted = False
        while index < len(body) and depth:
            char = body[index]
            if char == "'":
                if quoted and index + 1 < len(body) and body[index + 1] == "'":
                    index += 2
                    continue
                quoted = not quoted
            elif not quoted:
                if char == "(":
                    depth += 1
                elif char == ")":
                    depth -= 1
            index += 1
        if depth:
            raise ValueError("unclosed demo asset tuple")
        values = [sql_value(value) for value in split_sql_items(body[start:index - 1])]
        if len(values) != len(columns):
            raise ValueError("demo asset column/value count mismatch")
        row = dict(zip(columns, values, strict=True))
        records[row["asset_id"]] = row
        while index < len(body) and body[index] in ", \r\n\t":
            index += 1
    if len(records) != 6:
        raise ValueError(f"expected 6 demo assets, got {len(records)}")
    return records


def load_public_metadata(asset_ids: set[str]) -> tuple[dict[str, dict[str, Any]], int]:
    records: dict[str, dict[str, Any]] = {}
    for path in (MANIFEST, EXTRA):
        payload = read_json(path)
        documents = payload["documents"] if isinstance(payload, dict) else payload
        for document in documents:
            asset_id = document["asset_id"]
            if asset_id not in asset_ids:
                continue
            if asset_id in records:
                core = ("file", "title", "source_url", "publisher", "asset_type", "standard_codes")
                if any(records[asset_id][key] != document[key] for key in core):
                    raise ValueError(f"conflicting public metadata: {asset_id}")
                continue
            records[asset_id] = document
    return records, len(records)


def load_noaa_metadata(asset_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    trace = read_json(NOAA_TRACE)
    data = trace["api_traces"][1]["response"]["data"]
    asset = data["asset"]
    if asset["asset_id"] != asset_id:
        raise ValueError("NOAA trace asset mismatch")
    return asset, data["versions"]


def build_payload() -> tuple[dict[str, Any], dict[str, Any]]:
    tables = {name: read_json(DUMP / name) for name in DUMP_NAMES}
    benchmark = read_json(BENCHMARK)
    ontology_version = benchmark["ontology_version_id"]
    assets = tables["assets.json"]
    versions = tables["versions.json"]
    if len(assets) != benchmark["asset_count"] or len(versions) != len(assets):
        raise ValueError("frozen asset/version count mismatch")
    asset_by_id = {record["asset_id"]: record for record in assets}
    version_by_asset = {record["asset_id"]: record for record in versions}
    if len(asset_by_id) != len(assets) or set(asset_by_id) != set(version_by_asset):
        raise ValueError("asset/version identity mismatch")
    gold_ids = {asset_id for item in benchmark["items"] for asset_id in item["gold_asset_ids"]}
    if gold_ids != set(asset_by_id):
        raise ValueError(f"benchmark gold coverage mismatch: {sorted(gold_ids ^ set(asset_by_id))}")
    for asset in assets:
        version = version_by_asset[asset["asset_id"]]
        if version["version_no"] != asset["current_version"] or not version["content_text"].strip():
            raise ValueError(f"current version invalid: {asset['asset_id']}")

    sql = DEMO_SQL.read_text(encoding="utf-8")
    demo = demo_metadata(sql)
    public, public_count = load_public_metadata(set(asset_by_id) - set(demo) - {"OD-NOAA-MICROPLASTICS-2026"})
    noaa, noaa_versions = load_noaa_metadata("OD-NOAA-MICROPLASTICS-2026")
    if set(asset_by_id) != set(demo) | set(public) | {noaa["asset_id"]}:
        raise ValueError("metadata coverage is not exactly the 27 frozen assets")
    if public_count != 20:
        raise ValueError(f"expected 20 selected public documents, got {public_count}")

    documents: list[dict[str, Any]] = []
    document_sources: dict[str, str] = {}
    for asset_id in sorted(asset_by_id):
        asset = asset_by_id[asset_id]
        version = version_by_asset[asset_id]
        text = version["content_text"]
        if asset_id in demo:
            row = demo[asset_id]
            metadata = {
                "asset_type": row["asset_type"],
                "source_uri": row["source_uri"],
                "standard_codes": row["standard_codes"],
                "asset_attributes": row["attributes_json"],
            }
            if row["title"] != asset["title"] or f"'{text.replace(chr(39), chr(39) * 2)}'" not in sql:
                raise ValueError(f"demo text/title mismatch: {asset_id}")
            document_sources[asset_id] = "backend/db/init/03_seed_knowledge_demo.sql"
        elif asset_id in public:
            row = public[asset_id]
            extracted = row.get("extracted_file") or f"{asset_id}.txt"
            corpus_path = ROOT / "artifacts/open-data-eval/corpus" / extracted
            if not corpus_path.is_file() or corpus_path.read_text(encoding="utf-8") != text:
                raise ValueError(f"public source text mismatch: {asset_id}")
            metadata = {
                "asset_type": row["asset_type"],
                "source_uri": row["source_url"],
                "standard_codes": row["standard_codes"],
                "asset_attributes": {
                    "corpus": "mee-open-notifications",
                    "source_file": row["file"],
                    "text_chars": len(text),
                },
            }
            if row["title"] != asset["title"]:
                raise ValueError(f"public title mismatch: {asset_id}")
            document_sources[asset_id] = corpus_path.relative_to(ROOT).as_posix()
        else:
            if noaa["title"] != asset["title"]:
                raise ValueError("NOAA title mismatch")
            trace_version = next(
                item for item in noaa_versions if item["version_id"] == version["version_id"]
            )
            if trace_version["content_text"] != text:
                raise ValueError("NOAA source text mismatch")
            metadata = {
                "asset_type": noaa["asset_type"],
                "source_uri": noaa["source_uri"],
                "standard_codes": noaa["standard_codes"],
                "asset_attributes": noaa["attributes"],
            }
            document_sources[asset_id] = "artifacts/real-industry-data/knowledge-e2e-trace.json"
        documents.append({
            "asset_id": asset_id,
            "asset_version_id": version["version_id"],
            "title": asset["title"],
            "text": text,
            **metadata,
        })

    nodes_all = [node for node in tables["nodes.json"] if node["ontology_version_id"] == ontology_version]
    relations = [
        {key: relation[key] for key in (
            "relation_id", "source_node_id", "target_node_id", "relation_type", "review_status"
        )}
        for relation in tables["relations.json"]
        if relation["ontology_version_id"] == ontology_version
    ]
    if len(nodes_all) != benchmark["node_count"] or len(relations) != benchmark["relation_count"]:
        raise ValueError("ontology count mismatch")
    entity_items = [item for item in benchmark["items"] if item["category"] == "single2"]
    node_by_signature: dict[tuple[str, tuple[str, ...]], list[dict[str, Any]]] = {}
    for node in nodes_all:
        signature = (node.get("canonical_name") or node["name"],
                     tuple(sorted([node["source_asset_id"]] if node.get("source_asset_id") else [])))
        node_by_signature.setdefault(signature, []).append(node)
    reconstructed_nodes = []
    for item in entity_items:
        signature = (item["title_hint"], tuple(sorted(item["gold_asset_ids"])))
        candidates = node_by_signature.get(signature, [])
        if len(candidates) != 1:
            raise ValueError(f"ambiguous approved-node reconstruction: {item['id']}")
        reconstructed_nodes.append(candidates[0])
    if (len(reconstructed_nodes) != len(nodes_all)
            or len({node["node_id"] for node in reconstructed_nodes}) != len(nodes_all)):
        raise ValueError("approved-node reconstruction set mismatch")
    if any(relation["review_status"] != "approved" for relation in relations):
        raise ValueError("target ontology contains non-approved relations")
    node_ids = {node["node_id"] for node in nodes_all}
    if any(relation["source_node_id"] not in node_ids or relation["target_node_id"] not in node_ids
           for relation in relations):
        raise ValueError("ontology relation endpoint missing")
    nodes = [
        {
            "node_id": node["node_id"],
            "name": node["name"],
            "canonical_name": node["canonical_name"],
            "aliases": node["aliases"],
            "review_status": "approved",
            "review_status_basis": "unique title_hint + source_asset_id mapping to single2 items admitted by approved filter",
            "source_version_id": node["source_version_id"],
        }
        for node in sorted(nodes_all, key=lambda item: item["node_id"])
    ]

    with zipfile.ZipFile(ARCHIVE) as archive:
        archive_matches = {}
        for name in DUMP_NAMES:
            member = f"artifacts/db_dump/{name}"
            archive_matches[name] = sha256_bytes(archive.read(member)) == sha256_bytes((DUMP / name).read_bytes())
    if not all(archive_matches.values()):
        raise ValueError("archive/dump byte mismatch")

    payload = {"documents": documents, "nodes": nodes, "relations": relations}
    validate_payload(payload, benchmark)
    provenance = {
        "artifact_type": "frozen_retrieval_corpus_provenance",
        "snapshot": DEFAULT_OUT.relative_to(ROOT).as_posix(),
        "ontology_version_id": ontology_version,
        "benchmark_built_at": benchmark["built_at"],
        "counts": {"documents": len(documents), "nodes": len(nodes), "relations": len(relations)},
        "archive_dump_byte_matches": archive_matches,
        "sources": [source_record(path) for path in (
            ARCHIVE, BENCHMARK, MANIFEST, EXTRA, DEMO_SQL, NOAA_TRACE,
            *(DUMP / name for name in DUMP_NAMES),
            ROOT / "scripts/build_retrieval_benchmark.py",
        )],
        "document_metadata_sources": document_sources,
        "node_review_status_reconstruction": (
            "db_dump/nodes.json omits review_status. Each of the 100 single2 items maps uniquely by "
            "title_hint + gold source_asset_id to one of the 100 nodes; the archived benchmark builder only "
            "emits single2 after review_status == approved. This is a reproducible reconstruction, not an "
            "independently exported node-status column. Frozen entity item IDs also exhibit truncated "
            "nod_2026-0 prefix collisions, so IDs alone were not used."
        ),
        "text_verification": {
            "public_documents_exact_text_match": public_count,
            "demo_versions_exact_sql_literal_match": len(demo),
            "noaa_versions_exact_trace_match": 1,
        },
        "boundary": (
            "Rebuilds the frozen 2026-10-25 development corpus for current production-function recomputation. "
            "It is not a new test split, independent benchmark, field result, or ontology-efficiency experiment."
        ),
    }
    return payload, provenance


def validate_payload(payload: dict[str, Any], benchmark: dict[str, Any]) -> None:
    documents = payload["documents"]
    nodes = payload["nodes"]
    relations = payload["relations"]
    if len(documents) != 27 or len(nodes) != 100 or len(relations) != 200:
        raise ValueError("snapshot counts drifted")
    asset_ids = {document["asset_id"] for document in documents}
    gold_ids = {asset_id for item in benchmark["items"] for asset_id in item["gold_asset_ids"]}
    if asset_ids != gold_ids or len(asset_ids) != len(documents):
        raise ValueError("snapshot/gold identity mismatch")
    if any(not document["text"].strip() for document in documents):
        raise ValueError("empty document text")
    node_ids = {node["node_id"] for node in nodes}
    if any(node["review_status"] != "approved" for node in nodes):
        raise ValueError("non-approved snapshot node")
    if any(relation["review_status"] != "approved" or relation["source_node_id"] not in node_ids
           or relation["target_node_id"] not in node_ids for relation in relations):
        raise ValueError("invalid snapshot relation")


def self_test(payload: dict[str, Any], benchmark: dict[str, Any]) -> list[str]:
    passed: list[str] = []
    mutations = (
        ("missing gold asset", lambda value: value["documents"].pop()),
        ("unapproved node", lambda value: value["nodes"][0].update(review_status="proposed")),
        ("missing relation endpoint", lambda value: value["relations"][0].update(target_node_id="missing")),
    )
    for label, mutate in mutations:
        candidate = copy.deepcopy(payload)
        mutate(candidate)
        try:
            validate_payload(candidate, benchmark)
        except ValueError:
            passed.append(label)
        else:
            raise ValueError(f"self-test missed: {label}")
    return passed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--provenance", type=Path, default=DEFAULT_PROVENANCE)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    payload, provenance = build_payload()
    tests = self_test(payload, read_json(BENCHMARK))
    provenance["self_test"] = {"status": "passed", "mutations_detected": tests}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.provenance.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    args.provenance.write_text(json.dumps(provenance, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": "passed", "snapshot": str(args.out), "provenance": str(args.provenance),
        "counts": provenance["counts"], "self_test": tests,
        "snapshot_sha256": sha256_bytes(args.out.read_bytes()),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
