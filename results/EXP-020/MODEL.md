# MIRA EXP-020 checkpoint

Release name for the selected EXP-020.01 best checkpoint.
SHA-256: `5907854445a080e004be0d720936353676d9c64e83909ba773e697a89b7dde63`.

This is **not** the older ProjectVerba EXP-020 pilot in the historical
[current-model replay](../phase_b_current_models.md), nor the EXP-022.00 warm
start that was briefly called EXP-020 locally. The .01 checkpoint was chosen
over .05 because it had three fewer false positives for a difference of under
0.05 percentage points in micro-F1.

## Inputs and measurements

| Partition | Images | TACO | Roboflow | TrashNet |
|---|---:|---:|---:|---:|
| Fine-tuning | 1,000 | 533 | 287 | 180 |
| Development | 200 | 70 | 80 | 50 |
| Frozen Phase B replay | 805 | 313 | 0 | 492 |

Phase B is image-level material presence aggregated as micro-F1. At 640 px and
confidence 0.50, the model scored **86.34%**: 771 true positives, 60 false
positives and 184 misses. This is not box mAP. The epoch-2 development box
scores (mAP50 69.53%, mAP50–95 58.019%) are separate. The replay is a regression
benchmark, not proven independent of all warm-start training; no independent
sorter-camera validation or empty-belt stress test was completed.

Replay membership SHA-256:
`68ae9b18c5da99f853889e15b534447f099481704925dda0e7b4a119bf8f916a`.
Fine-tuning manifest SHA-256:
`c9c99e650ecf111acc097219142380a094696e6f483fb5d972fc81abf213a88e`.
Warm-start SHA-256: `39ca5c14d9d769b8e41170ee66543fa2f33c68d31624d0f0550ea2070ef4b53b`.
Raw source snapshot and dataset terms are covered in [Dataset Origins](../../docs/DATASET_ORIGINS.md).

## Training recipe

The original run used Ultralytics 8.4.222 on one Tesla T4, with fixed splits
from the pinned dataset. Given the staged YOLO dataset (train and val only)
and the EXP-022.00 warm-start checkpoint, the training settings were:

```python
from ultralytics import YOLO

YOLO("EXP-022.00-best.pt").train(
    data="dataset.yaml", device=0, epochs=12, optimizer="AdamW",
    lr0=0.00003, imgsz=640, batch=32, seed=2201, deterministic=True,
    workers=4, patience=0, warmup_epochs=0.0, warmup_bias_lr=0.00003,
    mosaic=0.0, mixup=0.0, copy_paste=0.0, plots=False,
)
```

The [archived training entry point](../../experiments/reproduce_exp020_01.py) also verifies the warm-start, manifest, and exact files before running. It expects source data supplied separately, not distributed with the weights.

Use the provided .pt artifact for inference. No matching ONNX or TFLite build
is announced. See [model weight notices](../../MODEL-LICENSES.md).
