"""MERIDIAN agent package.

This directory is named ``code`` (required entry point ``python3 code/main.py``),
which shadows the stdlib ``code`` module when the repo root is on sys.path.
The shim below re-exports stdlib ``code`` names (e.g. InteractiveConsole,
used by pdb/pytest) so both work.
"""
from __future__ import annotations

import importlib.util as _ilu
import sysconfig as _sysconfig
from pathlib import Path as _Path

try:
    _stdlib_code = _Path(_sysconfig.get_path("stdlib")) / "code.py"
    _spec = _ilu.spec_from_file_location("_meridian_stdlib_code_shim", _stdlib_code)
    if _spec is not None and _spec.loader is not None:
        _mod = _ilu.module_from_spec(_spec)
        _spec.loader.exec_module(_mod)
        for _k, _v in vars(_mod).items():
            if _k not in ("__name__", "__file__", "__cached__", "__loader__", "__spec__", "__path__"):
                globals().setdefault(_k, _v)
except Exception:
    pass
