"""The taskwirehq.com look for /review and /stats: the site's two fonts, served by the API itself.

The fonts are inlined as data: URIs in @font-face rather than served by a route. Every response carries
Cache-Control: no-store (app/auth.py), so a font route would send the same bytes on every page view
anyway; inlining needs no new route (tests/test_auth.py lists every route) and makes no request to
another host. Built once at import, not per render. Licences: static/fonts/OFL-*.txt.
"""

import base64
from pathlib import Path

from markupsafe import Markup

FONTS = Path(__file__).parent / "static" / "fonts"

# (family, file, weight range): the same descriptors as the site's styles.css
_FACES = (
    ("Instrument Sans", "InstrumentSans-Variable.woff2", "400 700"),
    ("JetBrains Mono", "JetBrainsMono-Variable.woff2", "100 800"),
)


def font_faces() -> Markup:
    rules = []
    for family, file, weight in _FACES:
        data = base64.b64encode((FONTS / file).read_bytes()).decode("ascii")
        rules.append(f'@font-face{{font-family:"{family}";src:url(data:font/woff2;base64,{data}) format("woff2");'
                     f"font-weight:{weight};font-style:normal;font-display:swap}}")
    # Markup: trusted CSS from our own files, so Jinja's autoescape leaves it as it is.
    return Markup("\n".join(rules))


FONT_FACES = font_faces()
