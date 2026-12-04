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

## Replay status

The previous [field replay](phase_b_field_benchmark_replay.md) documents the 24 legacy artifacts. The EXP-020 pilot PyTorch score is already recorded as 69.58% in [its benchmark report](exp020_pilot_benchmark.md). Do not use any of the training scores above as a substitute for pending 805-image scores on EXP-021.00–.03, EXP-022.00, or the EXP-020 ONNX export.
