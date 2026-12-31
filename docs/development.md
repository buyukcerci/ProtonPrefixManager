[Proton Prefix Manager](../README.md) · [Install](install.md) · [Using it](usage.md) · [Before you delete](safety.md) · [Similar tools](similar-tools.md) · **Development**

# Development

Requires Python 3.11+.

```sh
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"

.venv/bin/python main.py                      # run the app
.venv/bin/pytest                              # run the test suite

.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/mypy core/ ui/ main.py
```

The `core/` package must never import PySide6. `tests/test_core_no_qt.py`
enforces that.

Bug reports and pull requests are welcome. If a prefix is classified wrong,
please include the AppID and where the game is installed.
