# Ask the Regulations — Anonymous Artifact

Read-only artifact for the double-blind submission *"Ask the Regulations:
A Type-Stratified Study of Hybrid Retrieval over Small Domain Corpora with
Evidence-Audited Ontologies"* (Applied Data Science Track).

Every number reported in the paper falls into one of two classes:

* **(A) Offline-reproducible.** Ten scripts regenerate twelve JSON artifacts
  from the released files alone — no model calls, no network, no deployment.
  They were verified to produce output **field-for-field identical** to the
  released artifacts (see *Verification* below).
* **(B) Frozen snapshot.** The remaining artifacts are per-question rankings
  captured from the deployment's retrieval service. The snapshots themselves
  are released in full, and the harness that produced them is included, but
  re-running that harness requires the service and the cached
  embedding/reranker scores, which are not redistributable here.

Class (B) is stated explicitly per file below rather than left implicit.

## Layout

```
artifacts/
  benchmark.json                 306-question benchmark (4 types, frozen)      [B: build_retrieval_benchmark.py]
  eval_306_snapshot.json         frozen per-question rankings, six systems     [B: run_retrieval_eval.py]
  bm25_ablation.json             BM25 per-question rankings                    [B: run_bm25_ablation.py]
  routing_eval.json              router decisions, per-item features, confusion[A: run_router_eval.py]
  routing_threshold_sweep.json   threshold sweep 0.1-0.9                       [A: routing_threshold_sweep.py]
  router_equivalence.json        router vs per-type oracle: disagreement, CI   [A: router_equivalence.py]
  significance.json              paired Wilcoxon matrix (Holm-corrected)       [A: compute_significance.py]
  ontology_audit.json            as-extracted evidence audit                   [B: ontology_evidence_audit.py]
  audit_repaired.json            audit after the review-queue repair           [A: repair_evidence.py]
  repaired_evidence.json         the repair patch (34 citations + 4 aliases)   [A: repair_evidence.py]
  db_dump/                       read-only export of the ontology tables
    assets.json                  27 registered assets + titles
    nodes.json                   208 nodes across 6 ontology versions
    relations.json               relations + evidence_json
    versions.json                registered asset texts (content_text)
  corpus/                        31 registered/derived corpus texts (OD-SEA-*.txt)
  abstention_powered.json        47-query refusal pool statistics              [A: abstention_powered_analysis.py]
  error_analysis.json            routing errors / oracle misses / entity misses[A: error_analysis.py]
  entity_coverage_boost.json     entity-coverage ceiling probe                 [A: error_analysis.py]
  paraphrase_robustness.json     LLM-paraphrased title queries                 [A: paraphrase_robustness_analysis.py]
  extension_significance.json    significance tests for the extension sets     [A: extension_significance.py]
  learned_router_baseline.json   logistic router comparison                    [A: learned_router_baseline.py]
  entity_e1_results.json         second entity template (100 questions)        [B: run_retrieval_eval.py --bench/--out]
  refuse_ext_results.json        powered refusal pool per-item scores          [B: run_retrieval_eval.py --bench/--out]
  title_paraphrases.json         paraphrased-title benchmark                   [B: generate_title_paraphrases.py]
  title_para_results.json        per-system results on paraphrased titles      [B: run_retrieval_eval.py --bench/--out]
  robustness_template_loo.json   leave-one-template-out robustness             [B: run_retrieval_eval.py --bench/--out]
  dense_variants.json            chunking / reranker ablations                 [B: dense_variant_ablation.py]
  fire_domain_manifest.json      second-domain corpus manifest                 [B: build_fire_domain_corpus.py]
  fire_domain_eval.json          second-domain probe (fire-safety statutes)    [B: fire_domain_eval.py]
  growth_drift.json              live 27->34 growth replication (Sect. F4)     [B: growth_drift_eval.py]
scripts/                         19 scripts; [A]/[B] above maps each to its output
ID_COLLISION_CORRECTION_20261026.md   asset-id collision found and corrected during the audit
```

`corpus/` contains near-duplicate texts under different asset ids (for example
`OD-SEA-EX-01.txt` and `OD-SEA-DOC-2023-01.txt` are the same document). This is
the near-duplicate structure the paper measures, not a packaging error; it is
released so the title-bigram statistic and the entity-coverage probe can be
recomputed from the raw texts.

## Reproducing the headline numbers (class A)

Python 3.10+. Five scripts need `scipy`; `learned_router_baseline.py` also needs
`numpy` and `scikit-learn`. Everything else is standard library. Run from the
package root:

```bash
python scripts/repair_evidence.py               # audit replication + repair pass
python scripts/error_analysis.py                # error analysis + entity-coverage probe
python scripts/compute_significance.py          # paired Wilcoxon matrix + main_table.md
python scripts/run_router_eval.py               # router metrics, confusion, Wilcoxon
python scripts/routing_threshold_sweep.py       # cutoff sensitivity 0.1-0.9
python scripts/router_equivalence.py            # router vs oracle, paired-bootstrap CI
python scripts/abstention_powered_analysis.py   # 47-query refusal pool
python scripts/extension_significance.py        # extension-set significance
python scripts/paraphrase_robustness_analysis.py
python scripts/learned_router_baseline.py       # logistic router (5-fold, stratified)
```

`run_router_eval.py` and `routing_threshold_sweep.py` read titles and ontology
node names from `db_dump/`, pinned to the benchmark's ontology version
`ont_20261025131815_936b3738`. They deliberately do **not** query the live
deployment: it now serves 34 assets (Sect. F4), so a live query would silently
change the frozen reproduction.

`repair_evidence.py` aborts with exit code 2 unless its phase-1 replication
matches `ontology_audit.json` exactly (302/336, 180/200, 170/200, 96/100)
before it applies any repair.

## Verification

The ten class-A scripts were executed in a clean copy of this package placed
outside the authors' project tree, on CPython 3.10.11 (Windows) with
scipy 1.15.3, numpy 2.2.6, scikit-learn 1.7.2. The check was run twice: once on
the directory and once on a fresh extraction of the shipped `artifact_anon.zip`.

* 10 / 10 scripts exited 0 in both runs; total wall time 15.4 s for the zip run.
* All 12 regenerated JSON files are identical to the released ones after
  removing the `run_at` / `generated_at` timestamp fields. This includes
  `entity_coverage_boost.json`, whose `multi_covered` diagnostic counts over
  `corpus/` and therefore requires the near-duplicate texts to be present.
* `growth_drift.json` (class B) was additionally checked for offline
  self-consistency: all 16 per-category and overall aggregates recomputed
  from its own `per_item` rankings against `benchmark.json` golds match
  exactly, every router decision follows its stored `title_cover >= 0.5`,
  every router ranking equals the chosen specialist's ranking, and every
  `oracle2` ranking equals the per-type specialist. So the F4 numbers can be
  audited without the deployment even though the run itself cannot be repeated.

## Frozen snapshots (class B)

These scripts document how the class-B snapshots were produced. They need the
deployment's retrieval service at `127.0.0.1:18000`; four of them also need an
API key in a `.env` file at the package root (not released):

| script | needs |
|---|---|
| `build_retrieval_benchmark.py` | service (ontology + asset tables) |
| `run_retrieval_eval.py` | service + `.env` + embedding/reranker caches |
| `run_bm25_ablation.py` | service (asset texts) |
| `ontology_evidence_audit.py` | service (ontology + asset tables) |
| `dense_variant_ablation.py` | service + `.env` + embedding cache |
| `generate_title_paraphrases.py` | `.env` (LLM endpoint) |
| `build_fire_domain_corpus.py` | service (writes the fire-domain corpus) |
| `fire_domain_eval.py` | service + `.env` |
| `growth_drift_eval.py` | service (grown 34-asset corpus) |

The embedding and reranker caches are not released because they were produced
against a shared institutional MaaS endpoint that has since been retired. The
released snapshots contain every per-question ranking and score needed to
recompute all reported metrics, which is what the class-A scripts do.

## F4: the live growth replication

`growth_drift.json` re-scores the **same frozen 301 answerable questions**
against the corpus as it stood on 2026-11-14, after it grew from 27 to 34
assets. The seven added documents are listed in `corpus.added_titles`: a
statute codex's marine-pollution excerpts, the 2023 marine environment
protection law (a repealed historical version), and five annual ecological
environment bulletins (2018-2021, 2024).

Scope, stated plainly:

* **Measured:** BM25, Lex+Graph (the production service), the title-coverage
  router, and the two-system per-type oracle. Per-query latency is included.
* **Not measured:** the dense channel (`twostage`, `hybrid_rrf`,
  `hybrid_v3_titleboost`). The shared MaaS embedding endpoint was retired
  mid-project (ModelArts.81112), so the new assets cannot be embedded on the
  same footing as the frozen ones. Re-scoring dense rows would have silently
  ignored the seven new assets and reported a drift that was an artifact of
  the missing embeddings. Those rows are therefore absent rather than
  approximated.
* **Golds are pinned** to the registration-time tables. New assets compete for
  retrieval but cannot become gold, so the scoring stays strict.
* `frozen_reference` carries the 27-asset per-type aggregates for side-by-side
  comparison.

The finding is that growth **flipped** the specialist structure rather than
diluting it gradually: the graph-expanded specialist collapses on entity and
multi-hop queries while BM25 barely moves, so the router's frozen calibration
becomes anti-optimal. Routing calibration needs a growth trigger.

## Evidence audit

`audit_repaired.json` contains both snapshots: the audit of the ontology as
extracted (302/336 citations verbatim, 180/200 relation endpoints traceable,
170/200 relations fully traceable, 96/100 node names) and the audit after the
review-queue repair (336/336, 190/200, 190/200, 100/100). The repair replaces
each non-verbatim snippet with a verbatim span of the same cited document and
adds in-document aliases for four node names; the patch is itemized in
`repaired_evidence.json`.

Honest boundary: this is a deterministic string-traceability audit, not a
domain-expert gold-standard precision/recall. `ontology_audit.json` and
`audit_repaired.json` both carry that caveat in their `honest_boundary` field.

## Router equivalence

`router_equivalence.json` reports the agreement between the deployable rule
router and the per-type oracle over the 301 answerable queries: 6 disagreeing
pairs, identical hit@5 (.9701), mean MRR difference -.0066 with a
paired-bootstrap 95% CI of [-.015, 0] (20 000 resamples, seed 0). The
corresponding Wilcoxon test is in `routing_eval.json` under
`wilcoxon["routed_rule vs oracle_v2"]`: p = .1025, mean RR gain -.0066. The
router is statistically indistinguishable from the oracle it is meant to
approximate.