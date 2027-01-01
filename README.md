# MIRA: Machine Intelligence for Recycling Automation

**Jugend forscht 2027**

[![MIRA's website: waste detection for glass, metal, paper, plastic and trash](docs/images/website.png)](https://mira-vision.vercel.app/)

[![CI](https://github.com/jeremy341/MIRA-AI/actions/workflows/ci.yml/badge.svg)](https://github.com/jeremy341/MIRA-AI/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/mira-ai)](https://pypi.org/project/mira-ai/)

I started MIRA to see if an ordinary camera could tell glass, metal, paper, plastic and trash apart well enough to feed a sorter. The detector and local dashboard are working. The sorting arm in the dashboard is a simulator; this repository does not control a physical sorter.

## Try the detector

Install [`mira-ai` from PyPI](https://pypi.org/project/mira-ai/) with Python 3.11 or 3.12. The stable 1.1.0 package includes the EXP-014, EXP-018 and EXP-019 weights; you don’t need a Hugging Face account or separate weights download for the standard demo.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install mira-ai
mira models
mira live --model mira_exp014.pt
```

Or run `mira dashboard` and open [127.0.0.1:8000](http://127.0.0.1:8000). Use **Detect** for the connected camera, or stop the live stream before choosing a JPEG or PNG (up to 8 MB and 16 megapixels). Still-photo detections do not count toward camera sessions. The dashboard also supports session history, CSV/JSON exports, a print-ready HTML report, video and image batches, and same-image model comparison.

## Try the selected EXP-020 detector from this source checkout

EXP-020 is the selected research model (`.01` weights). It scores **86.34%**
material-presence micro-F1 on the same 805-photo post-training replay, not
bounding-box mAP or real sorter accuracy. It is included as a selectable
PyTorch model in the 2.0.0rc2 package; the stable PyPI demo above is unchanged.
EXP-018 weights are not bundled in RC2. To use the historical checkpoint,
run `mira pull exp018` before selecting it.

```bash
git lfs pull
python -m pip install ".[torch]"
mira detect photo.jpg --model exp020 --conf 0.50
```

See the [EXP-020 checkpoint record](results/EXP-020/MODEL.md) for training,
source counts, limitations and the distinction from the old EXP-020 pilot.

## What I measured

I started with a custom CNN and MobileNetV2, then moved to YOLOv8n and YOLO11n because the project needed bounding boxes, not just one label per picture. Combining more data brought in incompatible labels and setups, so I cleaned the classes and tried a more balanced training set.

| Experiment | Evaluation | mAP50 |
| --- | --- | ---: |
| EXP-014 | Earlier recorded baseline | 60.7% |
| EXP-018 | 415-image tabletop validation split | 90.6% |
| EXP-019 | Repeat on the same validation split | 90.58% |

EXP-019 repeated EXP-018 on that validation set; its 1,375-image reserved test split was **not** evaluated. The earlier baseline is not a head-to-head result on the later split. These scores don’t establish accuracy on household waste in the wild or on a physical sorter. Crumpled paper, cans seen from their opening, overlapping objects and unfamiliar conditions can all trip up the models. EXP-014 is still the live-demo default, not a claim that it wins on an independent test.

See [the experiment log](results/experiments_log.md) for setup, per-class numbers and export results. The training images are not stored in Git; [dataset origins and licensing](docs/DATASET_ORIGINS.md) are documented separately.
- [Current checkpoints and Phase B replay](results/phase_b_current_models.md)

## Compare two models from the current source

Use the current checkout for the explicit split behavior below. Follow the [source setup](CONTRIBUTING.md) and run `git lfs pull` after cloning to hydrate the bundled weight files. For the Svelte interface in a source checkout, see the [dashboard build instructions](mira/dashboard/ui/README.md).

Use a local YOLO-format dataset and explicitly choose its split:

```powershell
mira benchmark --models mira_exp014.pt mira_exp019.pt --dataset C:/datasets/mira/dataset.yaml --split test --max-images 1375 --output comparison.json
```

Adjust the image limit to cover your split; the CLI defaults to 100. Provide a label file for every image, empty for a deliberate negative. A missing split or label stops the run instead of silently using training data. Verify that the test images were outside training for **both** models before calling them an independent holdout.

The current source uses the same Ultralytics detector for first-party benchmarks and the live/still workflows, without tracking in the benchmark. Custom adapters can use different inference code; reports identify the backend. Do not compare a new run directly with historical results from a different benchmark or backend.

## Train on your own data

From the current source, see [custom detection training and the vision workbench roadmap](docs/VISION_WORKBENCH.md) for the dataset format and CLI workflow.

## Try the unreleased pipeline from source

The current checkout adds a [Python API](docs/guides/python-api.md), [command-line tools](docs/guides/command-line.md), and a [sorting replay and simulation workflow](docs/guides/sorting.md). The published package above does not include these additions. See the [2.0 migration guide](docs/guides/migration-2.0.md) before relying on the new `mira` import name or optional dependency groups. The dashboard still defaults to a simulated sorter; this integration does not validate any physical hardware.

## Code and further reading

- [Project website and research notes](https://mira-vision.vercel.app/)
- [Model card, extra weights and ONNX/TFLite exports](https://huggingface.co/Jeremy341/MIRA-AI)
- [Dataset tools, training and benchmark code](mira/pipeline/) and [dashboard contract](docs/dashboard-v2/CONTRACT.md)
- [Development and testing](CONTRIBUTING.md) and [CI runs](https://github.com/jeremy341/MIRA-AI/actions/workflows/ci.yml)

I used AI tools for parts of the coding and debugging. The problem choice, dataset experiments, model comparisons and decisions about what worked were my own.

[MIT source license](LICENSE) · [Model weight notices](MODEL-LICENSES.md)
