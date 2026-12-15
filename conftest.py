"""
conftest.py (repo root) — lets `python3 -m pytest` run EVERY prototype's tests together.
=====================================================================================

THE PROBLEM
    Each prototype is a standalone folder with its own top-level modules (`app.py` in gift-notice,
    intake and next-step-board; `companion.py`, `digest.py`, ...). Test files do `import app`.
    In one pytest process, the first `app` imported stays cached in sys.modules, so the next test
    file silently gets ANOTHER prototype's app ("module 'app' has no attribute 'PROTOS'").
    Run one file at a time, everything passes; run them together, they clash.

THE FIX (no test file changes)
    Every test module is imported through IsolatedModule: just before the import, any cached
    module whose name is also a module file in some prototype folder (app, companion, digest,
    server, ...) is dropped from sys.modules, and the test's own folder goes to the front of
    sys.path. The test's `import app` therefore always loads its OWN prototype's app.py. Modules
    already imported by earlier test files keep working: they hold references to their own
    module objects.

PORTS: every test already starts its mock API / page on a free ephemeral port (socket bind to 0),
    so nothing here touches ports, and nothing uses the shared demo mock on 8787.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
# Top-level module names that more than one standalone folder could provide.
LOCAL_NAMES = {p.stem for d in [ROOT / "core", *sorted((ROOT / "prototypes").glob("*"))] if d.is_dir()
               for p in d.glob("*.py") if not p.name.startswith("test_") and p.stem != "__init__"}


class IsolatedModule(pytest.Module):
    """A test module imported with ITS OWN folder's modules, not whatever an earlier test cached."""

    def _getobj(self):
        for name in LOCAL_NAMES:
            sys.modules.pop(name, None)
        # Root tests use the data-layer app package. Prototype folders also
        # contain app.py and may still be ahead of the root on sys.path.
        folder = str(ROOT if self.path.parent == ROOT / "tests" else self.path.parent)
        if folder in sys.path:
            sys.path.remove(folder)
        sys.path.insert(0, folder)
        return super()._getobj()


def pytest_pycollect_makemodule(module_path, parent):
    if module_path.name.startswith("test_"):
        return IsolatedModule.from_parent(parent, path=module_path)
    return None
