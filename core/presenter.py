"""Presenter mode for the demo pages: show only what a judge needs, fold the rest behind "Show details".

On when DEMO_PRESENTER=1 (run_demo.py sets it) or the page URL has ?details=0; ?details=1 turns it off.
The decision runs in the browser (design-system/presenter.js), so every page keeps all of its content in
the DOM: elements with class "detail" are hidden in presenter mode, elements with class "pres" show only in it.

Each demo server answers GET /design-system/tokens.css and /design-system/presenter.js through asset().
"""
from __future__ import annotations

import os
from pathlib import Path

DS = Path(__file__).resolve().parents[1] / "design-system"


def default_on() -> bool:
    return os.environ.get("DEMO_PRESENTER") == "1"


def asset(path: str):
    """(body bytes, content type) for a design-system asset path, or None."""
    path = path.split("?", 1)[0]
    if path == "/design-system/tokens.css":
        return (DS / "tokens.css").read_bytes(), "text/css; charset=utf-8"
    if path == "/design-system/presenter.js":
        js = f"window.QWELL_PRESENTER = {'true' if default_on() else 'false'};\n" + (DS / "presenter.js").read_text()
        return js.encode(), "text/javascript; charset=utf-8"
    return None


# One line for each page's <head>.
HEAD = ('<link rel="stylesheet" href="/design-system/tokens.css">'
        '<script src="/design-system/presenter.js"></script>')
