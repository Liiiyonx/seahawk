#!/usr/bin/env bash
# Seed-repeat experiment for the supervised perception channel (R1-3 variance).
# Fresh 60-epoch runs, seeds 0/1/2, current stack; then test-split eval of best+last.
set -u
cd "$(dirname "$0")/.." || exit 1
PY="/c/Users/Liii/AppData/Local/Programs/Python/Python310/python.exe"
export PYTHONIOENCODING=utf-8
RUNS="D:/seahawk-work/runs"
mkdir -p artifacts/metrics
for s in 0 1 2; do
  "$PY" -c "
from ultralytics import YOLO
m = YOLO('yolo11s.pt')
m.train(data='ml/configs/floatwaste_litter.yaml', epochs=60, patience=15, batch=4,
        imgsz=1280, device='0', workers=2, project='D:/seahawk-work/runs',
        name='floatwaste_seed${s}', exist_ok=False, seed=${s}, deterministic=True,
        close_mosaic=10, amp=True, optimizer='auto', plots=False)
" > "$RUNS/seed${s}_train.log" 2>&1
  echo "TRAIN seed=${s} exit=$?"
done
for s in 0 1 2; do
  for w in best last; do
    "$PY" ml/scripts/evaluate_public_litter.py --manifest-dir ml/datasets/manifests_public \
      --split test --channel yolo11 --weights "$RUNS/floatwaste_seed${s}/weights/${w}.pt" \
      --imgsz 1280 --device 0 --label-space litter \
      --output "artifacts/metrics/public_floatwaste_yolo11_test_seed${s}_${w}.json" \
      > "$RUNS/seed${s}_eval_${w}.log" 2>&1
    echo "EVAL seed=${s} weights=${w} exit=$?"
  done
done
echo "SEED_REPEATS_ALL_DONE"