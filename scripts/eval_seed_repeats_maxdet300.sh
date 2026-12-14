#!/usr/bin/env bash
# Re-eval the 3-seed weights with the ORIGINAL protocol (--conf 0.001 --max-det 300).
# run_seed_repeats.sh's eval pass omits --max-det (default 100), which truncates
# detections and breaks comparability with public_floatwaste_yolo11_test.json.
# Run ONLY after run_seed_repeats.sh prints SEED_REPEATS_ALL_DONE.
set -u
cd "$(dirname "$0")/.." || exit 1
PY="/c/Users/Liii/AppData/Local/Programs/Python/Python310/python.exe"
export PYTHONIOENCODING=utf-8
RUNS="D:/seahawk-work/runs"
for s in 0 1 2; do
  for w in best last; do
    "$PY" ml/scripts/evaluate_public_litter.py --manifest-dir ml/datasets/manifests_public \
      --split test --channel yolo11 --weights "$RUNS/floatwaste_seed${s}/weights/${w}.pt" \
      --imgsz 1280 --device 0 --label-space litter --conf 0.001 --max-det 300 \
      --tag "floatwaste_test_yolo11s_seed${s}_${w}_maxdet300" \
      --output "artifacts/metrics/public_floatwaste_yolo11_test_seed${s}_${w}.json" \
      > "$RUNS/seed${s}_eval_${w}_maxdet300.log" 2>&1
    echo "EVAL300 seed=${s} weights=${w} exit=$?"
  done
done
echo "SEED_EVALS_MAXDET300_DONE"