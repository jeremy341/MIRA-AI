# MIRA: waste detection and sorting

[![CI](https://github.com/jeremy341/MIRA-AI/actions/workflows/ci.yml/badge.svg)](https://github.com/jeremy341/MIRA-AI/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/mira-ai)](https://pypi.org/project/mira-ai/)
[![Python](https://img.shields.io/pypi/pyversions/mira-ai)](https://pypi.org/project/mira-ai/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Hugging Face](https://img.shields.io/badge/%F0%9F%A4%97-Jeremy341%2FMIRA--AI-yellow)](https://huggingface.co/Jeremy341/MIRA-AI)

MIRA detects five kinds of waste from Python or the command line, then can replay detections through a sorting layer that chooses bins without hardware.

## Install

Python 3.11 or 3.12 is required. To use the toolkit in this source checkout:

```bash
python -m pip install -e .
```

The current bundled models are PyTorch `.pt` files. `mira pull` can fetch a published model when you need a model that is not already installed. Downloads are explicit; MIRA does not fetch a model during ordinary detection.

## Python in a few lines

Run from the repository root:

```python
from mira import Detector

detector = Detector("exp019")
result = detector("website/static/figures/detect-01.jpg")

print(result.counts())
for detection in result:
    print(detection.class_name, round(detection.confidence, 3), detection.box)
```

The sample image currently produces one glass detection. `Result` also provides JSON, CSV, plotting, saving, and filtering methods. See the [Python API guide](docs/guides/python-api.md).

## Command line

Detect one image, folder, video, or camera source:

```console
mira detect website/static/figures/detect-01.jpg
```

For all current command names and example output, see the [command-line guide](docs/guides/command-line.md).

## Sorting replay

Create a small video from the sample photos and replay it through the simulated sorting engine:

```console
python scripts/make_conveyor_demo.py conveyor.mp4
mira sort conveyor.mp4 --policy examples/policy.yaml --driver simulated --stride 8 --log sort.jsonl --report sort-report.json
```

The demo run processed 46 sampled frames and made 9 decisions: 3 went to `bin_2`, and 6 were rejected for low confidence. The simulated driver moved nothing. These figures describe this generated video and policy, not sorting accuracy. Read the [sorting guide](docs/guides/sorting.md) and [demo guide](docs/guides/demo.md) before interpreting them.

## Dashboard

Run `mira dashboard` to serve the local dashboard at `http://127.0.0.1:8000`. The dashboard includes detection, sessions, models, analytics, and settings pages. In a source checkout, build the UI first with the commands in [CONTRIBUTING.md](CONTRIBUTING.md). Live camera inference is available as a workflow, but has not been evaluated with a real camera.

## Models and scores

The source package bundles `mira_exp014.pt`, `mira_exp018.pt`, and `mira_exp019.pt`. The default model is EXP-019. Model names such as `exp019` and `mira_exp019` resolve to the bundled file. Models can also be found in the project `models/detection` folder and the user model folder `~/.mira/models`; set `MIRA_MODELS_DIR` to override the user folder.

Fetch a published model explicitly:

```console
mira pull exp019
```

EXP-018 scored 90.6% mAP50 on a 415-image validation split. EXP-019 scored 90.58% mAP50 on the same validation split. These are validation scores only. EXP-019's 1,375-image independent test split was not evaluated. MIRA has no real-camera evaluation yet, the Raspberry Pi has not been tested, and the sorting arm is simulated unless you connect and configure a driver.

## Guides and examples

- [Python API](docs/guides/python-api.md)
- [Command line](docs/guides/command-line.md)
- [Sorting policies and drivers](docs/guides/sorting.md)
- [Migration to 2.0](docs/guides/migration-2.0.md)
- [Conveyor demo](docs/guides/demo.md)
- [Runnable examples](examples/README.md)
- [Dataset origins](docs/DATASET_ORIGINS.md)
- [Experiment log](results/experiments_log.md)

## Project status

The 2.0 toolkit work is in progress in this source tree. This checkout's CLI currently reports version 1.1.0, so these 2.0 APIs and guides should not be read as a published 2.0 release. The sorting engine can replay recorded video with a simulated driver. Real-camera evaluation and physical sorting remain untested.

## Links

- Project site: [mira-vision.vercel.app](https://mira-vision.vercel.app/)
- Research and experiment history: [project research page](https://mira-vision.vercel.app/en/research)
- Python package: [mira-ai on PyPI](https://pypi.org/project/mira-ai/)
- Additional model files: [Hugging Face](https://huggingface.co/Jeremy341/MIRA-AI)
- [Changelog](CHANGELOG.md)
- [Issues](https://github.com/jeremy341/MIRA-AI/issues)

## License

MIRA is licensed under the MIT License. See [LICENSE](LICENSE).
