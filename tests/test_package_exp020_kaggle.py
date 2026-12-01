import json
from zipfile import ZipFile

import pytest

from scripts import package_exp020_kaggle as kaggle


def test_private_bundle_embeds_expected_runner(tmp_path):
    output = tmp_path / "bundle"
    kaggle.package("demo-user/exp020", "demo-user/exp020-data", ".", output)
    metadata = json.loads((output / "kernel-metadata.json").read_text())
    notebook = json.loads((output / metadata["code_file"]).read_text())
    assert metadata["is_private"] is True
    assert metadata["enable_gpu"] is True
    assert metadata["dataset_sources"] == ["demo-user/exp020-data"]
    sources = ["".join(x["source"]) for x in notebook["cells"] if x["cell_type"] == "code"]
    for code in sources:
        compile(code, metadata["code_file"], "exec")
    assert "--check-prepared" in sources[-2]
    assert "--train" in sources[-1]
    assert all("kernels push" not in code for code in sources)
    with pytest.raises(FileExistsError):
        kaggle.package("demo-user/exp020", "demo-user/exp020-data", ".", output)


@pytest.mark.parametrize("invalid", ["../data", "a/../data", "/absolute", "C:/data", "a//b"])
def test_dataset_subdir_rejects_escaping_paths(invalid):
    from argparse import ArgumentTypeError

    with pytest.raises(ArgumentTypeError):
        kaggle.subdir(invalid)


def test_zip_unpack_rejects_unexpected_members(tmp_path):
    work = tmp_path / "working"
    data = tmp_path / "input" / "datasets" / "demo-user" / "exp020-data"
    work.mkdir()
    data.mkdir(parents=True)
    with ZipFile(data / kaggle.DATASET_ARCHIVE, "w") as out:
        out.writestr("../escape", "no")
    settings = {
        "SOURCE_FILES": {},
        "DATASET_REF": "demo-user/exp020-data",
        "DATASET_SUBDIR": ".",
        "DATASET_ARCHIVE": kaggle.DATASET_ARCHIVE,
        "DATASET_METADATA": kaggle.DATASET_METADATA,
        "EXPECTED_MANIFEST_SHA": None,
    }
    setup = kaggle.SETUP.replace("/kaggle/working", work.as_posix()).replace(
        "/kaggle/input", (tmp_path / "input").as_posix()
    )
    with pytest.raises(RuntimeError, match="Invalid entry"):
        exec(compile(setup, "notebook setup", "exec"), settings)
    assert not (work / "escape").exists()
