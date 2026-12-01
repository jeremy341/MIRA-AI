# Run EXP-020 on Kaggle

EXP-020 tests whether weighting Roboflow more heavily changes mixed-source performance with the same YOLO11n architecture. The [experiment config](../experiments/exp020_yolo11n_roboflow_dominant.yaml) calls for **6,000 unique training images**: 4,200 Roboflow, 1,200 TACO, 300 dmedhi, and 300 TrashNet. Train for 120 epochs at 640px, batch 32, with AdamW and seed 2026. This experiment does not train on MIRA camera footage. Test the trained checkpoint separately on new camera sessions before choosing a demo model.

## 1. Check and build the dataset

Create a Python 3.11+ environment with Pillow and PyYAML. Use the existing repo input layout from [Dataset Origins](DATASET_ORIGINS.md) and the source loaders, or pass `--sources PATH` for a folder with **four separately labeled five-class YOLO roots**, one each named `roboflow`, `taco`, `dmedhi`, and `trashnet`. Each root has `images/train`, `labels/train`, `images/val`, and `labels/val`; optional test images use the same paired layout. Each source must declare the order `glass, metal, paper, plastic, trash` in `dataset.yaml` or `data.yaml`. Do not pass a raw 64-class Roboflow export as an already-remapped root.

```powershell
py -3 scripts/run_exp020.py --preflight --sources C:/datasets/exp020-sources
py -3 scripts/run_exp020.py --prepare-only --sources C:/datasets/exp020-sources --output datasets/exp020_roboflow_dominant
```

Omit `--sources` to use the original loader paths (the legacy dmedhi Parquet converter additionally needs PyArrow). Preparation keeps the source holdouts out of training, audits byte and decoded-pixel duplicates, and fails on a shortfall rather than sampling with replacement or borrowing validation photos. Check `audit.json`, `manifest.jsonl`, and the per-source counts. Decoded-pixel deduplication does not guarantee different scenes or catch crops and other near duplicates.

**The stock Roboflow project is too small for the current plan.** It [lists 2,783 images total](https://universe.roboflow.com/jerry-jukbu/trash-detection-1fjjc-uqlv1), before holding any aside. EXP-020 needs 4,200 usable Roboflow training images. The legacy TACO split also needs checking against the 1,200 training requirement. Use qualifying larger exports or revise the experiment under a separate variant name. Sign-in alone cannot fix missing data. Do not treat a smaller smoke run as the 6,000-image experiment.

## 2. Make a notebook and attach the data

Replace `YOUR_KAGGLE_NAME` with your lower-case Kaggle username.

```powershell
py -3 scripts/package_exp020_kaggle.py --kernel YOUR_KAGGLE_NAME/mira-exp020-training --dataset YOUR_KAGGLE_NAME/mira-exp020-data --prepared datasets/exp020_roboflow_dominant
```

This writes `artifacts/exp020-kaggle/exp020.ipynb`, private notebook metadata, and `dataset-upload/exp020-dataset.zip`. The ZIP contains only the validated dataset files. The command does not contact Kaggle. Upload the ZIP as a **private** Kaggle dataset if your source licenses and permissions allow it; keep source attribution. Then import the notebook, attach that dataset as input, select a GPU, and enable internet for the pinned Python packages and YOLO11n starter weights. The notebook checks that the mounted manifest matches the local package. Run the check cell first; the last cell starts training.

Already have the exact prepared folder mounted under your Kaggle dataset? Omit `--prepared` when generating the notebook and pass `--dataset-subdir` if the prepared files are in a subfolder of that resource. The runner still validates its manifest before training. To run directly after checking out the code in a Kaggle notebook:

```bash
python scripts/run_exp020.py --check-prepared --prepared /kaggle/input/datasets/OWNER/SLUG
python scripts/run_exp020.py --train --prepared /kaggle/input/datasets/OWNER/SLUG --runs-dir /kaggle/working/runs --device 0
```

## 3. Optional: sign in and submit from your PC

Kaggle's [official CLI](https://github.com/Kaggle/kaggle-cli/blob/main/docs/README.md#authentication) can use browser OAuth. Sign in yourself on the PC and keep all credentials there:

```powershell
py -3.11 -m pip install --user --upgrade kaggle
py -3.11 -m kaggle auth login
py -3.11 -m kaggle kernels list --mine
```

After you have created the exact private dataset, you can save the private notebook without starting training:

```powershell
py -3.11 -m kaggle kernels push -p artifacts/exp020-kaggle --no-run
```

When you deliberately want to use GPU quota, submit without `--no-run` and select an available accelerator, for example `--accelerator NvidiaTeslaT4`. Use the [Kaggle notebook CLI reference](https://github.com/Kaggle/kaggle-cli/blob/main/docs/kernels.md#kaggle-kernels-push) for accelerator flags, run status, and output downloads. The repo scripts never submit a notebook or upload datasets on their own.

## 4. Interpret the result

The runner validates the best checkpoint on the configured held-out split and writes its metrics and weights under the run directory, with ONNX enabled by default. Use `--eval-test` to score the sealed test split once you have finalized the model. Use `--export tflite` for INT8 only, `--export onnx --export tflite` for both, or `--export none` when you only want weights and metrics. For real-camera validation, use entirely separate recording sessions and report recall and false positives alongside any frame-level F1. Treat the [historical field benchmark](../results/field_benchmark_results.md) as a different protocol, not as deployment evidence.
