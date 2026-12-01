# Migration to MIRA 2.0

The import package is now `mira`. The `src` name remains as a deprecated alias for one release so existing imports can be updated gradually.

## Change imports

Before:

```python
from src.detector import Detector
from src.results import Result
```

Use:

```python
from mira import Detector, Result
```

The same modules are available under the new package name:

```python
from mira.detector import Detector
from mira.results import Result
from mira.sorting import SortingEngine, SortPolicy
```

## What still works

- `import src...` continues to resolve through a compatibility alias in this transition release and emits a `DeprecationWarning`.
- The `mira` command name is unchanged. Existing commands such as `mira train`, `mira live`, and `mira dashboard` remain registered in this checkout.
- Old config and data paths in the repository are not renamed by this package import change.

## Removal in 2.1

The `src` compatibility alias is removed in 2.1. Change `src` imports to `mira` before upgrading. There is no replacement import named `src` after removal.
