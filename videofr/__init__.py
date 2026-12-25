"""Moteurs de traduction et de doublage local de VideoFR."""

import tomllib
from pathlib import Path

with (Path(__file__).resolve().parents[1] / "pyproject.toml").open("rb") as _metadata:
    _project = tomllib.load(_metadata)["project"]

__version__ = _project["version"]
__license__ = _project["license"]
VERSION_LABEL = f"VideoFR v{__version__}"
