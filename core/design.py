"""Apply the QWELL design system to a page as it is served.

style_page(html) inlines design-system/tokens.css and design-system/bridge.css
just before </head> and adds the q-app q-site classes to <body>. Inlining keeps
every prototype self-contained on its own port. Presentation only: the page's
markup, ids and scripts are untouched. If the files are missing the page is
returned unchanged.
"""
from __future__ import annotations

import base64
import re
from pathlib import Path

DS = Path(__file__).resolve().parent.parent / "design-system"
_cache: str | None = None


def _style_block() -> str:
    global _cache
    if _cache is None:
        try:
            tokens = (DS / "tokens.css").read_text(encoding="utf-8")
            bridge = (DS / "bridge.css").read_text(encoding="utf-8")
            mark = base64.b64encode((DS / "logo" / "qwell-mark.png").read_bytes()).decode()
        except OSError:
            _cache = ""
            return _cache
        logo = f":root{{--q-logo-mark:url(data:image/png;base64,{mark})}}"
        _cache = f"<style id=\"qwell-design-system\">{tokens}\n{logo}\n{bridge}</style>"
    return _cache


def style_page(page: str | bytes) -> str | bytes:
    as_bytes = isinstance(page, bytes)
    text = page.decode("utf-8") if as_bytes else page
    block = _style_block()
    if block and "qwell-design-system" not in text:
        def add_class(m: re.Match) -> str:
            attrs = m.group(1)
            cm = re.search(r'class=(["\'])(.*?)\1', attrs)
            if cm:
                return "<body" + attrs.replace(cm.group(0), f'class="q-app q-site {cm.group(2)}"', 1) + ">"
            return f'<body class="q-app q-site"{attrs}>'
        text = re.sub(r"<body([^>]*)>", add_class, text, count=1)
        if "</head>" in text:
            text = text.replace("</head>", block + "</head>", 1)
        else:
            text = block + text
    return text.encode("utf-8") if as_bytes else text
