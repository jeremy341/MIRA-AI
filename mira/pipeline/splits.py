"""Dataset split names shared by the benchmark and the lightweight CLI parser."""

from typing import Literal

DatasetSplit = Literal["train", "val", "test"]
DATASET_SPLITS: tuple[DatasetSplit, ...] = ("train", "val", "test")
