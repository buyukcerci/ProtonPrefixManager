"""The installed console script must point at a real, importable callable."""

from __future__ import annotations

import importlib
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_console_script_target_is_importable() -> None:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    scripts = data["project"]["scripts"]
    assert "proton-prefix-manager" in scripts
    module_name, _, attr = scripts["proton-prefix-manager"].partition(":")
    module = importlib.import_module(module_name)
    assert callable(getattr(module, attr))
