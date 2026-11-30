"""Dataset metadata shared by detection training and future model registration."""

from pathlib import Path

import yaml

from ..exceptions import ConfigError


def load_detection_training_classes(dataset: str | Path) -> list[str]:
    """Read the class IDs declared in a local YOLO dataset YAML, without invoking the trainer."""
    path = Path(dataset).expanduser()
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise ConfigError(f"Cannot read detection dataset YAML '{path}': {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"Detection dataset '{path}' must be a YAML mapping.")

    if data.get("download"):
        raise ConfigError(f"Detection dataset '{path}' must not include a download hook. Prepare the data locally.")

    for split in ("train", "val"):
        value = data.get(split)
        paths = value if isinstance(value, list) else [value]
        if not paths or not all(isinstance(item, str) and item.strip() for item in paths):
            raise ConfigError(f"Detection dataset '{path}' must declare a non-empty '{split}' path or list of paths.")

    names = data.get("names")
    if isinstance(names, dict):
        by_id: dict[int, str] = {}
        for key, label in names.items():
            if type(key) is int and key >= 0:
                index = key
            elif isinstance(key, str) and key.isascii() and key.isdecimal() and len(key) < 10:
                index = int(key)
            else:
                raise ConfigError(f"Invalid class ID {key!r} in detection dataset '{path}'.")
            if index in by_id:
                raise ConfigError(f"Duplicate class ID {index} in detection dataset '{path}'.")
            by_id[index] = label
        if sorted(by_id) != list(range(len(by_id))):
            raise ConfigError(f"Class IDs in detection dataset '{path}' must be consecutive and start at zero.")
        names = [by_id[index] for index in range(len(by_id))]

    if not isinstance(names, list) or not names or not all(isinstance(name, str) and name.strip() for name in names):
        raise ConfigError(f"Detection dataset '{path}' must declare non-empty class labels under 'names'.")
    if len({name.strip().casefold() for name in names}) != len(names):
        raise ConfigError(f"Detection dataset '{path}' contains duplicate class labels.")
    if "nc" in data and (type(data["nc"]) is not int or data["nc"] != len(names)):
        raise ConfigError(f"Detection dataset '{path}' has an 'nc' value that does not match 'names'.")
    return names
