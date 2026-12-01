"""The old `src` import name keeps working for one release and points at the same modules as `mira`."""

import importlib
import subprocess
import sys


def test_src_alias_resolves_to_the_same_modules():
    code = (
        "import warnings\n"
        "warnings.simplefilter('ignore')\n"
        "import mira.config, src.config\n"
        "assert src.config is mira.config\n"
        "from src.exceptions import MiraError\n"
        "from mira.exceptions import MiraError as New\n"
        "assert MiraError is New\n"
        "import src\n"
        "assert src.__version__ == mira.__version__\n"
        "import mira.detection_common, src.detector\n"
        "from mira.detector import Detector\n"
        "assert src.detector is mira.detection_common\n"
        "assert Detector is mira.Detector\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_importing_src_warns():
    code = (
        "import warnings\n"
        "with warnings.catch_warnings(record=True) as caught:\n"
        "    warnings.simplefilter('always')\n"
        "    import src\n"
        "assert any(issubclass(w.category, DeprecationWarning) and 'mira' in str(w.message) for w in caught)\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_mira_is_importable():
    assert importlib.import_module("mira").__version__
