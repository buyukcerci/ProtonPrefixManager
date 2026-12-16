"""Shared pytest fixtures and environment setup."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _apparent_file_sizes(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Count file sizes in bytes, not disk blocks, unless a test opts out.

    The scanner totals allocated blocks, which depend on the filesystem
    the tests run on. Most tests check exact totals of tiny files, so they
    use st_size; tests marked real_disk_usage see the real block count.
    """
    if request.node.get_closest_marker("real_disk_usage") is not None:
        return
    from core import scanner

    monkeypatch.setattr(scanner, "_allocated_bytes", lambda info: info.st_size)
