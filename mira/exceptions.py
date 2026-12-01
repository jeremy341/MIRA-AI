# Centralized exception hierarchy for MIRA.


class MiraError(Exception):
    # Base exception for all MIRA errors.
    pass


class ConfigError(MiraError):
    pass


class ModelError(MiraError):
    # Model loading or inference error.
    pass


class DatasetError(MiraError):
    pass


class CameraError(MiraError):
    pass


class PipelineError(MiraError):
    # Pipeline execution error.
    pass


def missing_extra_message(extra: str, feature: str) -> str:
    """Return a short install hint for a feature supplied by an optional extra."""
    return f'{feature} requires the {extra} extra. Install it with: pip install "mira-ai[{extra}]".'
