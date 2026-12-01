# MIRA vision workbench

MIRA's waste detector remains the bundled example and the original research project. The workbench should also train, evaluate, and run user-provided models without replacing the research checkpoints or redefining their results.

## Train a detector on your own dataset

Start with a local YOLO detection dataset. Use an absolute dataset root for portability across machines and run folders, and give every class a name. For example:

```yaml
path: /absolute/path/to/my-dataset
train: images/train
val: images/val
test: images/test  # optional; keep it independent
names:
  0: square
  1: circle
```

Prepare the dataset locally and remove any `download` hook from its YAML. Use corresponding YOLO box annotations under `labels/train` and `labels/val`. Keep training, validation, and test images separate. On Windows, a root such as `C:/datasets/shapes` works in the YAML. You can preview the dataset declaration without loading a model, then train:

```sh
mira train --dataset /absolute/path/to/my-dataset/dataset.yaml --dry-run
mira train --dataset /absolute/path/to/my-dataset/dataset.yaml --device cpu --epochs 10 --batch-size 4 --name shapes
```

For an explicit custom dataset, the CLI starts from `yolo11n.pt` unless you choose a model. The trainer may fetch that pretrained checkpoint if it isn't cached. Pass `--model /path/to/trusted-local.pt` for local weights, or a supported model YAML to start from an architecture rather than pretrained weights. Use `--config` to change options like input size, workers, or output directory. Dry run checks configuration and class/split declarations; the trainer checks the actual image files and annotations during training.

The command prints the actual checkpoint location. A successful training run writes `best.pt` and, when checkpoint labels are available, a `best.yaml` sidecar with the task, runtime, input size, and class order. Keep these files together. This does not yet add trained models to the dashboard automatically.

## Build order and acceptance checks

| Stage | What it delivers | Acceptance check |
| --- | --- | --- |
| 1. Custom detection training | Local dataset and arbitrary YOLO labels; preserve them with the checkpoint. | Train and reopen a tiny non-waste model; reject malformed class metadata; preserve explicit waste-model overrides. |
| 2. Use that model end to end | Shared CLI/dashboard registry and labels from checkpoints or explicit metadata. Generic overlays, session data, and reports; Waste Detection stays available. | Use a non-waste model on a photo and webcam; verify the same class in saved output, and reopen an old waste session unchanged. |
| 3. Evaluate custom datasets | Explicit splits and dataset-to-model label mapping; comparable runs use the same dataset and settings. | Missing or mismatched labels fail clearly; no fallback to training data; independent test results remain separate. |
| 4. More training and inference tasks | Classification first, then segmentation and pose; each gets the proper data format, renderer, and metrics. | Train, evaluate, and run one real example per supported task. No tracking or detection metrics on classification. |
| 5. More model families | Add explicit runtime adapters after the task contracts work, starting with one non-YOLO ONNX model for inference. Training uses separate framework-specific adapters. | Document exactly which tasks, model families and formats work. ONNX import alone does not mean a model is trainable in MIRA. |

Keep imports local and treat checkpoints as trusted code inputs, especially PyTorch files. Do not add executable model uploads to the dashboard. GPU or paid remote training is not required for the first milestone.
