# MIRA Phase B: current checkpoints

This is the follow-up to the [November 30 Phase B replay](phase_b_field_benchmark_replay.md), not the separate 57-image outdoor box-mAP test.

## Shared field protocol

- Use the frozen 805-image `mira_v2` validation split: 313 TACO, 492 TrashNet; class supports are 114 glass, 146 metal, 249 paper, 336 plastic, and 110 trash.
- Score image-level material presence at confidence **0.50**, counting each material once per image. Report micro-F1 overall, by source and by material. Do not rank box localization with this number.
- Compare PyTorch at 640 pixels under Ultralytics 8.4.222 / Torch 2.9.1 CPU. Keep each TFLite export at its native input size and distinguish formats in tables.
- The archived EXP-014 reference is **85.84% overall, 74.57% TACO, 95.36% TrashNet** (767 TP / 65 FP / 188 FN). The 805 images are a fixed regression benchmark, not an independent sorter-camera holdout.

## Recovered checkpoint provenance

The table shows training CSV peaks by validation mAP50–95, **not Phase B**. EXP-021's separate saved-checkpoint box-validation and upstream test scores are in [the pilot report](exp020_pilot_benchmark.md#follow-up-exp-021-pilot-results). Source counts and best-checkpoint files are recorded in the [JSON receipt](phase_b_current_models.json).

| Run | Kaggle version | Epoch | Box mAP50 | Box mAP50–95 |
| --- | --- | ---: | ---: | ---: |
| EXP-020 pilot | [376413577](https://www.kaggle.com/code/jeremydarko/mira-exp-020-projectverba-pilot/output?scriptVersionId=376413577) | 118 | 50.88% | 35.32% |
| EXP-021.00 | [376576327](https://www.kaggle.com/code/jeremydarko/mira-exp-021-00-pilot-ratio?scriptVersionId=376576327) | 98 | 43.57% | 28.59% |
| EXP-021.01 | 376555148 | 79 | 24.88% | 16.06% |
| EXP-021.02 | 376576342 | 69 | 32.49% | 18.17% |
| EXP-021.03 | [376555149](https://www.kaggle.com/code/jeremydarko/mira-exp-021-03-projectverba-only?scriptVersionId=376555149) | 91 | 33.10% | 18.84% |
| EXP-022.00 | [378043428](https://www.kaggle.com/code/jeremydarko/mira-exp-022-00-exp-014-wild-cleanup?scriptVersionId=378043428) | 116 | 60.36% | 50.52% |


EXP-020 is the completed 3,000-image pilot; the 6,000-image plan is a different run. EXP-022.00 started from stock YOLO11n on the original EXP-014 split. The TACO training changes were two label fixes and removal of one exact duplicate. The manifest had 5,213 training images; the trainer loaded 5,212 after skipping one corrupt Roboflow JPEG. All 1,588 original validation images were unchanged. The reported epoch-116 mAP50–95 peak was 50.52%; the separately revalidated saved checkpoint rounded to 50.5%.

## Phase B results

| Checkpoint | px | F1 overall | F1 TACO | F1 TrashNet | Precision | Recall | TP / FP / FN |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| EXP-014 PyTorch (fresh control) | 640 | 85.92% | 74.69% | 95.36% | 92.51% | 80.21% | 766 / 62 / 189 |
| EXP-020 pilot PyTorch | 640 | 69.77% | 53.12% | 82.59% | 79.78% | 61.99% | 592 / 150 / 363 |
| EXP-021.00 PyTorch | 640 | 63.25% | 51.90% | 72.09% | 77.11% | 53.61% | 512 / 152 / 443 |
| EXP-021.01 PyTorch | 640 | 64.74% | 43.44% | 80.25% | 78.31% | 55.18% | 527 / 146 / 428 |
| EXP-021.02 PyTorch | 640 | 64.57% | 46.27% | 77.41% | 76.21% | 56.02% | 535 / 167 / 420 |
| EXP-021.03 PyTorch | 640 | 34.31% | 12.50% | 48.87% | 54.05% | 25.13% | 240 / 204 / 715 |
| EXP-022.00 PyTorch | 640 | 86.02% | 75.34% | 95.03% | 92.74% | 80.21% | 766 / 60 / 189 |
| EXP-020 pilot ONNX | 640 | 69.74% | 53.57% | 82.15% | 78.86% | 62.51% | 597 / 160 / 358 |

**EXP-022.00 PyTorch** leads the new checkpoints in overall F1; **EXP-022.00 PyTorch** leads them on the TACO slice. The following new checkpoints beat the same-run EXP-014 reference: EXP-022.00 PyTorch.

EXP-022.00 was **+0.10 pp** overall and **+0.64 pp** on TACO, with **-0.32 pp** on TrashNet. It found the same number of correct material presences as EXP-014 and made 2 fewer false detections. This is a narrow benchmark result, not a reliable deployment win.

**Replay precision:** The exact EXP-014 checkpoint, panel counts, threshold and nominal runtime were used, but the per-image decisions were not bit-identical to the previous replay. The archived reference was 767 / 65 / 188. Rank new candidates against the fresh reference in the same table; do not treat tiny cross-run differences as improvements.

The [JSON receipt](phase_b_current_models.json) contains checkpoint hashes, exact counts, and per-material and per-source results. The fixed panel is not independent camera footage; neither a pooled improvement nor a change in rank certifies sorter deployment. The on-disk best checkpoints were scored without inspecting periodic training snapshots to pick a field winner.

The new checkpoints and EXP-014 control are complete; the remaining legacy export reruns are still pending. The [historical replay](phase_b_field_benchmark_replay.md) remains the original record.
