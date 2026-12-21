# Dataset Origins

All dataset origins for people to download them from their original sources. The final balanced dataset is built from these sources, and the license information is included in the table below. 
The dataset is not included in this repository.


## Final Balanced Dataset Sources

The final no-SortWaste balanced dataset was built from these sources:

| Source | Canonical origin | Notes |
|---|---|---|
| dmedhi | https://huggingface.co/datasets/dmedhi/garbage-image-classification-detection | Object detection dataset |
| TACO | https://github.com/pedropro/TACO | Trash annotations in context |
| Roboflow Trash Detection | https://universe.roboflow.com/jerry-jukbu/trash-detection-1fjjc-uqlv1 | Local export: CC BY 4.0, July 5, 2026 |
| TrashNet | https://github.com/garythung/trashnet | SAM-labeled locally for detection |

TrashNet is also available as a dataset mirror at:
https://huggingface.co/datasets/garythung/trashnet

## Excluded Source

WaRP was used in earlier experiments but is excluded from the final balanced
dataset becaue it made the results worse:

https://github.com/AIRI-Institute/WaRP

also make sure to check out all the TOS as WaRP is research only and not for commercial use.
## EXP-020 refinement and benchmark

EXP-020 uses three separate partitions. The first two come from a pinned
TACO + Roboflow + TrashNet source snapshot. The 805-image Phase B benchmark
is a separate fixed TACO/TrashNet evaluation set, not part of the 1,200-image
fine-tuning split.

| Source | Fine-tuning | Development validation | Fixed Phase B benchmark |
|---|---:|---:|---:|
| [TACO](https://github.com/pedropro/TACO) | 533 | 70 | 313 |
| [Roboflow Trash Detection](https://universe.roboflow.com/jerry-jukbu/trash-detection-1fjjc-uqlv1) | 287 | 80 | 0 |
| [TrashNet](https://github.com/garythung/trashnet) | 180 | 50 | 492 |
| **Total** | **1,000** | **200** | **805** |

The 1,000 training images contain 2,002 boxes; the 200 development images
contain 471. Material support counts **images**, not boxes: glass 59, metal
121, paper 237, plastic 713 and trash 131 in training. Images can have
multiple materials. The checkpoint uses the original audited .01 labels;
the later .08 coordinate corrections are a separate experiment.

The audit found no exact image overlap between the active training split and
either development or Phase B. This does not establish that the earlier
warm-start weights never saw Phase B images. Weak near-full-frame TrashNet
boxes remain in this source mix, and no sorter-camera source or verified
empty-belt negatives were identified in the active split. See the
[experiment record](../results/experiments_log.md#exp-020-current-research-reference)
for the metric and score.

## Excluded Source

WaRP was used in earlier experiments but is excluded from the final balanced
dataset for EXP-018 and EXP-019 because combining it with the other sources did not improve the recorded result:

https://github.com/AIRI-Institute/WaRP

also make sure to check out all the TOS as WaRP is research only and not for commercial use.
