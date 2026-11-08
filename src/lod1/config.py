"""Load the TOML configuration for a planning area."""

import tomllib
from pathlib import Path

from . import ROOT

DEFAULT_CONFIG = ROOT / "config" / "bishan.toml"


def load(path: Path | str = DEFAULT_CONFIG) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)
