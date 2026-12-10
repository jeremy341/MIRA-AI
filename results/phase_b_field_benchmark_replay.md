# MIRA Field Benchmark Replay

24 artifacts × 805 images = 19,320 completed image evaluations. All artifacts use the same 955 material presences. Confidence: 0.50. Scores are image-level micro-F1, not box-level mAP.

The July raw file has three ground-truth totals: EXP-006 PyTorch 955, its INT8 export 848, and nine others (including EXP-014) 839. The reconstructed panel matches the EXP-006 PyTorch supports class by class. Treat the old columns as historical records, not scores on the same panel. No independent or live deployment claims.

## Takeaways

- EXP-014 led PyTorch at **85.84% F1**, close to the historical 85.82%. Its counts were different, so the matching rounded value is not exact reproduction.
- EXP-017 INT8 (640px) had the highest overall F1 at **86.34%**; EXP-017 ONNX scored **86.10%**.
- EXP-018/019 PyTorch scored **92.98% on TrashNet** but **12.80% on TACO**. EXP-014 PyTorch scored **95.36%** and **74.57%**, respectively. The source breakdown matters more than a single pooled number when deciding what to test on the actual camera.

## PyTorch 640

| Artifact | F1 all | Precision | Recall | F1 TACO | F1 TrashNet | July F1 |
|---|---:|---:|---:|---:|---:|---:|
| `mira_exp014.pt` | 85.84% | 92.19% | 80.31% | 74.57% | 95.36% | 85.82% |
| `mira_exp017.pt` | 84.41% | 92.40% | 77.70% | 70.72% | 95.56% | not tested |
| `mira_exp011.pt` | 80.25% | 86.74% | 74.66% | 75.94% | 84.00% | 80.15% |
| `mira_exp006.pt` | 77.93% | 83.31% | 73.19% | 75.69% | 79.87% | 77.77% |
| `mira_exp013.pt` | 77.77% | 87.24% | 70.16% | 53.12% | 96.24% | 78.01% |
| `mira_exp015.pt` | 76.83% | 89.09% | 67.54% | 51.65% | 94.70% | 77.35% |
| `mira_exp018.pt` | 65.14% | 96.70% | 49.11% | 12.80% | 92.98% | not tested |
| `mira_exp019.pt` | 65.14% | 96.70% | 49.11% | 12.80% | 92.98% | not tested |
| `mira_exp016.pt` | 14.96% | 46.96% | 8.90% | 11.83% | 17.49% | not tested |

## ONNX 640

| Artifact | F1 all | Precision | Recall | F1 TACO | F1 TrashNet | July F1 |
|---|---:|---:|---:|---:|---:|---:|
| `mira_exp017.onnx` | 86.10% | 93.07% | 80.10% | 73.41% | 96.52% | not tested |
| `mira_exp018.onnx` | 66.44% | 97.18% | 50.47% | 12.80% | 94.64% | not tested |
| `mira_exp019.onnx` | 66.44% | 97.18% | 50.47% | 12.80% | 94.64% | not tested |

## TFLite 640

| Artifact | F1 all | Precision | Recall | F1 TACO | F1 TrashNet | July F1 |
|---|---:|---:|---:|---:|---:|---:|
| `mira_exp017_int8.tflite` | 86.34% | 93.20% | 80.42% | 73.43% | 96.84% | not tested |
| `mira_exp009_int8.tflite` | 79.35% | 85.22% | 74.24% | 78.75% | 79.87% | 79.49% |
| `mira_exp015_int8.tflite` | 78.01% | 89.55% | 69.11% | 53.98% | 95.14% | 77.98% |
| `mira_exp014_int8.tflite` | 72.07% | 95.99% | 57.70% | 33.33% | 95.10% | 72.83% |
| `mira_exp013_int8.tflite` | 69.87% | 93.98% | 55.60% | 20.60% | 96.55% | 70.68% |
| `mira_exp018_int8.tflite` | 63.51% | 97.40% | 47.12% | 5.44% | 93.08% | not tested |
| `mira_exp019_int8_640.tflite` | 63.51% | 97.40% | 47.12% | 5.44% | 93.08% | not tested |
| `mira_exp016_int8.tflite` | 8.02% | 60.29% | 4.29% | 8.94% | 7.16% | not tested |

## TFLite 320

| Artifact | F1 all | Precision | Recall | F1 TACO | F1 TrashNet | July F1 |
|---|---:|---:|---:|---:|---:|---:|
| `mira_detector_wild_int8.tflite` | 56.54% | 86.08% | 42.09% | 15.35% | 79.43% | not tested |
| `mira_exp019_int8_320.tflite` | 55.09% | 96.59% | 38.53% | 0.43% | 84.27% | not tested |
| `mira_exp006_int8.tflite` | 52.34% | 64.86% | 43.87% | 13.44% | 84.86% | 52.82% |
| `mira_exp011_int8.tflite` | 0.00% | 0.00% | 0.00% | 0.00% | 0.00% | 0.00% |

The two published EXP‑018/019 PyTorch files use identical model tensors, so matching scores are expected. See the coverage notes below for unavailable checkpoints.

See [current checkpoint provenance and replay status](phase_b_current_models.md) for EXP-020 through EXP-022.00.

## Method and coverage

- Replayed on 2026-11-30. The reconstructed `mira_v2` split has 313 TACO photos and 492 TrashNet photos, selected using the historical seed-42 recipe and the order of the [canonical TrashNet archive](https://github.com/garythung/trashnet). The class supports in MIRA order are glass 114, metal 146, paper 249, plastic 336, trash 110.
- Based on the [July evaluator](https://github.com/jeremy341/MIRA-AI/blob/8285aad187dee4e83f4d4fb1a4dfa1ab4134bb11/src/field_benchmark.py), each class counts once per photo; box location is not scored. The 0.50 threshold applies to every artifact, including INT8. PyTorch and ONNX used 640px, while TFLite used each file’s actual input size.
- CPU runtimes: Ultralytics 8.4.222, PyTorch 2.9.1+cpu, LiteRT 2.4.1, ONNX Runtime 1.24.4. The main models were pinned to [this Hugging Face revision](https://huggingface.co/Jeremy341/MIRA-AI/tree/a586178a3d8adc22ab77bf3f75940813765a7c81). The distinct older INT8 export was recovered from [Git](https://github.com/jeremy341/MIRA-AI/commit/15fef19).
- The [July raw results](https://github.com/jeremy341/MIRA-AI/blob/bce815d03ef812506fb538d41be0f0c628c9b261/results/bench_20260713_180127/benchmark_results.json) are the source for the comparison column. Their positive label counts differ across rows. The original per-model image lists are unavailable, so this is a common-split replay of the **method**, not an exact recreation of every historical row.
- EXP-005 and EXP-008 checkpoints were not recovered; EXP-009 is represented by its published INT8 export. The archived EXP-006-derived INT8 exports are listed by filename, not assigned unverified EXP-007 or EXP-010 IDs. EXP-020 is planned only and has no score here.
- These are development-source photos, not a new camera holdout. The results do not establish live sorting accuracy or edge-device speed, and do not replace the separate [experiment log](experiments_log.md) or the historical [field results](field_benchmark_results.md).
