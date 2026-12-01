# EXP-020 pilot: shared benchmarks and training review

**Decision:** Keep EXP-014 as the demo default. The completed 3,000-image EXP-020 ProjectVerba pilot did not beat EXP-014 on either shared benchmark. The planned 6,000-image EXP-020 has not been evaluated. These results do not replace a test on the actual sorting camera.

## What was measured

| Evaluation | EXP-014 | EXP-020 pilot | Reference |
| --- | ---: | ---: | --- |
| July field replay, material-presence micro-F1 | 85.84% | 69.58% | 805 images, 955 positive image/class pairs; confidence 0.50 |
| Post-Event Waste v1, box mAP50 | 7.50% | 4.64% | 57 images, 602 boxes; EXP-015 leads the tested PyTorch files at 12.73% |
| Post-Event Waste v1, box mAP50–95 | 2.61% | 1.69% | EXP-015: 4.22% |
| Each run's own validation, box mAP50 / mAP50–95 | 60.7% / 50.6% | 50.87% / 35.33% | Different splits. Not a head-to-head comparison. |

The field replay includes 313 TACO and 492 TrashNet images. Each material can count once per image, regardless of box overlap. The original July reports have inconsistent ground-truth counts, so the score here is for the frozen reconstruction. Both models used sources represented in this replay during development, and exact EXP-014 training membership is unavailable. The pilot package records excluding historical field images from training; that does not make the replay a fresh camera holdout for every model.

| Field metric | EXP-014 | EXP-020 pilot |
| --- | ---: | ---: |
| Precision | 92.19% | 79.81% |
| Recall | 80.31% | 61.68% |
| TACO F1 | 74.57% | 52.59% |
| TrashNet F1 | 95.36% | 82.59% |
| General-trash F1 | 57.95% | 26.14% |
| True positives / false positives / false negatives | 767 / 65 / 188 | 589 / 149 / 366 |

The outdoor set is from a single event and includes repeated viewpoints. At confidence 0.25 and matching IoU 0.50, the pilot found 37 of the 602 labeled objects (6.15% recall). The AP sweep uses a 0.001 confidence floor and NMS IoU 0.70. This is a stress test, not a deployment ranking. Both shared comparisons use PyTorch at 640 px (Ultralytics 8.4.222, Torch 2.9.1 CPU). EXP-014 was rerun on the field set and reproduced the earlier per-image decisions; EXP-015 was rerun on the outdoor set and reproduced its earlier score. EXP-014's outdoor result is from the frozen baseline. The EXP-020 ONNX export was not scored here.

## What EXP-014 actually trained on

The [experiment ledger](experiments_log.md) reports a roughly 6,802-image corpus across train and validation: 1,497 TACO images (in-context waste), 2,527 TrashNet images (tabletop), and about 2,778 images from the Roboflow Trash Detection export. These are reported corpus totals, **not** per-source training counts. The [archived merge script](https://github.com/jeremy341/MIRA-AI/blob/99da41e306ea494c4f395591f10e489b420e5f0b/scripts/merge_dataset_model1.py) preserved the existing TACO/TrashNet split, mapped the 64 Roboflow classes to MIRA's five labels, and sent Roboflow's upstream validation and test images to validation. It did not preserve a separate Roboflow test set.

A reconstruction using the [historical split builder](https://github.com/jeremy341/MIRA-AI/blob/1dcb99a/scripts/build_raw_dataset.py) and [July replay membership](https://github.com/jeremy341/MIRA-AI/pull/13) puts EXP-014 at roughly **1,184 TACO + 2,035 TrashNet training images**, or about **62% of an estimated 5,214 training images**. This subtracts the replay’s 313 TACO and 492 TrashNet validation images from the ledger’s source totals, and the ledger’s 1,588 validation images from its 6,802 total. It is an estimate, not the original training manifest. The pilot had **750 TACO plus TrashNet images (25%)**. The historical builder also labeled TrashNet with full-image boxes, so the strong TrashNet replay score shows material recognition at the chosen confidence, not tight localization.

The EXP-020 pilot instead trained on 850 original Roboflow v14 + 1,250 ProjectVerba v1 + 600 TACO + 150 dmedhi + 150 TrashNet. That is 70% Roboflow including ProjectVerba, 20% TACO, 5% dmedhi and 5% TrashNet **by training image count**. The mixed validation had 2,191 images; the 605-image upstream Roboflow test was not included in the mixed validation score. No MIRA camera footage was evaluated.

**Leading hypothesis:** EXP-014 got useful coverage from combining more tabletop and in-context examples with Roboflow, and possibly benefited from different labels and augmentation. The pilot's largest measured deficit is on TACO, and general trash is the weakest class. That is reason to test source mix and label policy, not proof either caused the gap. Dataset size, source versions, label mapping, optimizer, seed, framework version and augmentation also changed. The actual run logs matter more than the config templates: EXP-014 used optimizer `auto`, patience 100, mixup 0.1 and copy-paste 0.1; the pilot used AdamW (initial LR 0.001), patience 30, and mixup/copy-paste 0.0. Both started from pretrained YOLO11n at 640 px, batch 32, and ran all 120 epochs. Both set `close_mosaic: 10`, so a late drop in training loss is not evidence of overfitting on its own.

## Did 120 epochs overfit?

Numbers below are from the epoch CSVs, not the separate final checkpoint validation. Each row uses that run's own split.

| Run | Peak epoch mAP50–95 | Epoch 120 mAP50–95 | Mean at epochs 101–110 → 111–120 |
| --- | ---: | ---: | ---: |
| EXP-014 | 50.61% (107) | 50.08% | 50.29% → 50.00% |
| EXP-020 pilot | 35.32% (118) | 34.84% | 33.98% → 34.83% |

- **EXP-014:** Training classification loss fell from a 101–110 mean of 0.7910 to 0.5782 over the last ten epochs, while validation classification loss moved from 0.8314 to 0.8355. Together with the small AP dip, that's consistent with mild late overfitting or a plateau, not a collapse. Epoch 115 contains a non-finite *training* box-loss entry; it wasn't used to assess that trend.
- **EXP-020 pilot:** Training loss kept falling and validation losses flattened, but mean validation AP still improved in the final ten epochs. A small drop from peak to last does not establish sustained overfitting. More epochs are not the first thing to try, and these curves cannot tell us which epoch would work best on a fresh camera set. Only the exported best checkpoint was run on the shared benchmarks.

## Next run

1. Collect and freeze fresh sorter-camera data with items grouped by physical object and capture session. Cover all five labels, ambiguous trash, lighting changes, overlap, and empty-tray negatives. Use a development split for tuning and keep a separate final test untouched. Check source IDs and exact/near-duplicate images against training.
2. Run the equal-budget source-mix comparison below. Test augmentation or scale up a winning mix separately. Report per-source and per-class coverage and audit ambiguous trash labels, rather than assuming that source percentages guarantee useful coverage.
3. Save epoch checkpoints (for example 60, 90, 105, 120 and best validation AP). Compare them on the development split without looking at the final test. Select on material recall and empty-tray false activations at a stated operating threshold; also report box mAP and material confusion. Verify the target hardware/export before replacing the demo default.

### Candidate training mixes

Use **1,200 training images each**, at 640 px, with the same pretrained YOLO11n checkpoint, optimizer, augmentation, label rules, training budget, and independent camera development split. Match material coverage as far as the source allows, and record any unavoidable imbalance instead of padding with duplicates. These are comparison recipes, not claims about the exact historical EXP-014 train split.

| Candidate | Original Roboflow v14 | New ProjectVerba v1 | TACO | TrashNet | dmedhi | What it tests |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| A. Pilot-ratio control | 340 | 500 | 240 | 60 | 60 | What 70/20/5/5 does at the same image budget |
| B. EXP-014-inspired | 480 | 0 | 360 | 360 | 0 | A less Roboflow-heavy blend with more tabletop and in-context examples |
| C. ProjectVerba blend | 0 | 480 | 360 | 360 | Whether ProjectVerba improves or hurts the same blend when it replaces v14 |
| D. ProjectVerba-only | 0 | 1,200 | 0 | 0 | Whether the newly sourced data works on its own or needs the other domains |

Compare **B vs C** with the exact same TACO and TrashNet images. **C vs D** tests adding diverse domains at a fixed budget, while **A** gives a fairer baseline than the existing 3,000-image run. A and D fit within the counts used in the pilot (including 1,250 ProjectVerba training images); confirm enough still pass the new deduplication and class checks. B and C require **210 more eligible TrashNet training images** beyond the 150 used in the pilot. Audit the original labeled training archive, without borrowing from either holdout. If that pool falls short, reduce *all* four runs to the same feasible size rather than reducing only B and C. Verify that every class is actually represented in D before spending GPU time.

Start with **A, B and D** to learn whether the older-style blend or new data alone is promising. Add C to test whether ProjectVerba is useful in the blend. For all comparisons, evaluate the unchanged EXP-014 checkpoint alongside the candidates. If a blend wins, scale that blend up and repeat on another seed. If the sorter-camera results are still weak, try a separate fine-tune from EXP-014 with new labeled camera *training* data, comparing camera-only against camera plus a small replay sample from the older sources. Keep the camera test untouched and check for regressions on the old benchmarks.

## Evidence and identities

- EXP-014: archived [run arguments](https://github.com/jeremy341/MIRA-AI/blob/99da41e306ea494c4f395591f10e489b420e5f0b/results/exp014_yolo11n_tnr/args.yaml) and [epoch CSV](https://github.com/jeremy341/MIRA-AI/blob/99da41e306ea494c4f395591f10e489b420e5f0b/results/exp014_yolo11n_tnr/results.csv).
- EXP-020 pilot: [Kaggle v2 output](https://www.kaggle.com/code/jeremydarko/mira-exp-020-projectverba-pilot/output?scriptVersionId=376413577) (requires project access). See `runs/exp020/args.yaml`, `results.csv` and `exp020-results.json` in the output archive. The packaged run is distinct from the repo's [6,000-image plan](../experiments/exp020_yolo11n_roboflow_dominant.yaml).
- [July replay protocol and baseline tables](https://github.com/jeremy341/MIRA-AI/pull/13); [outdoor data source](https://www.kaggle.com/datasets/sumn2u/posteventwaste/versions/3). Outdoor evaluator revision: `c99b6f21e61ff22a288e70df2f3507d53c7f6f5d`.

| Artifact | SHA-256 |
| --- | --- |
| EXP-014 PyTorch checkpoint | `f7eece4fdf17f380c69f4a7ae61b0c67bf7b8ad14bbdcd40dc3d3d39c8307a83` |
| EXP-020 pilot best PyTorch checkpoint | `40053e70a0518f4c3ba8f3c9f2141c7145feaf1eeb2e786dca74102d99daf3a9` |
| EXP-020 pilot epoch CSV | `e3c7953687e9eaae47b4de8371bde04c32b0db1ca75069e0bed8d3b7710e7eb8` |
| EXP-020 pilot runtime dataset manifest | `96e8fe9f54dd5734ee8e4c3c19bf1e40eeaeac50930064cee0972a05139683f6` |
| Field replay manifest | `bc4c03d177209203708d008a5096b9ed2fda7f259458c21d94fe1cb11328b7db` |
| Outdoor v1 manifest | `a2a3d0d53a1c8745911d93a0c226b8cced206bfa71732082b2cc4ddfae25a9b3` |

## Follow-up: EXP-021 pilot results

All four pilots completed 120 epochs at 640 px, using the same YOLO11n starting checkpoint, seed 2026, and 1,200 training images each. The 2,191-image mixed validation set and separate 605-image upstream Roboflow test set were identical across runs; the holdout manifest SHA-256 was `8ee302936408a60706232dbd3c885be12755608acf66c79a661f4a60bdb5f482`. These splits contain no sorter-camera data.

| Run | Training mix | Validation mAP50 | Validation mAP50–95 | Test mAP50 | Test mAP50–95 | Test recall |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| EXP-021.00 | Mixed control: original v14 + ProjectVerba + TACO + dmedhi + TrashNet | 43.55% | 28.55% | 53.29% | 34.27% | 52.61% |
| EXP-021.01 | EXP-014-inspired: original v14 + TACO + TrashNet | 24.79% | 15.99% | 24.47% | 14.41% | 31.41% |
| EXP-021.02 | ProjectVerba + the same TACO and TrashNet examples as .01 | 32.56% | 18.20% | 44.38% | 25.54% | 46.11% |
| EXP-021.03 | ProjectVerba only | 33.14% | 18.86% | 51.56% | 32.19% | 51.46% |

The mixed control led both holdouts; the ProjectVerba-only model was close on the Roboflow test. That test is not a substitute for the actual sorter. Keep EXP-014 as the deployment baseline until EXP-014, EXP-021.00, and EXP-021.03 are compared on the same held-out sorter footage, including empty-tray segments. Report both missed items and false triggers.
