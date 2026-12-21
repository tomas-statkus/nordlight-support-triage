"""The taskwirehq.com look on /review and /stats (app/theme.py, templates/_theme.css): the fonts are the
API's own and actually allowed to load, and the pages ask no other host for anything."""

import re
from datetime import date

import pytest

from app.auth import SECURITY_HEADERS
from app.main import templates

EMPTY_REVIEW = {"tickets": [], "unsent": [], "sent": [], "reviewer": "reviewer", "tokens": {}, "problems": {},
                "claims_blocked": {}, "claim_status": {}, "latest": {}}
EMPTY_STATS = {"days": 30, "real_only": True, "real_since": date(2026, 12, 21), "reviewer": "reviewer",
               "versions": {}, "flagged": [], "flagged_shown": 0, "version_label": str, "share": lambda a, b: ""}


@pytest.fixture(scope="module", params=[("review.html", EMPTY_REVIEW), ("stats.html", EMPTY_STATS)],
                ids=["review", "stats"])
def page(request) -> str:
    name, context = request.param
    return templates.get_template(name).render(context)


def test_both_fonts_are_inlined(page):
    for family in ("Instrument Sans", "JetBrains Mono"):
        assert re.search(rf'@font-face\{{font-family:"{family}";src:url\(data:font/woff2;base64,[A-Za-z0-9+/=]{{1000,}}\)',
                         page), family


def test_no_request_to_another_host(page):
    # Anything the browser would fetch: src=, <link href=>, CSS url() and @import. Links (<a href>) are not fetched.
    fetched = re.findall(r'\bsrc=["\']?([^"\'\s>]+)', page)
    fetched += re.findall(r'<link\b[^>]*\bhref=["\']?([^"\'\s>]+)', page)
    fetched += re.findall(r'url\(\s*["\']?([^"\')\s]+)', page)
    fetched += re.findall(r'@import\s+(?:url\()?["\']?([^"\')\s;]+)', page)
    assert fetched, "expected the inlined fonts at least"
    assert all(not re.match(r"(?i)(https?:)?//", url) for url in fetched), fetched


def directives(policy: str) -> dict[str, list[str]]:
    parts = (d.split() for d in policy.split(";") if d.strip())
    return {p[0].lower(): p[1:] for p in parts}


def test_the_csp_lets_the_inlined_fonts_and_the_inline_style_load():
    """No font-src, style-src or default-src today means no limit. Whoever adds one must allow data: fonts
    and the pages' inline <style>, or the pages fall back to system fonts and lose their layout silently."""
    csp = directives(SECURITY_HEADERS["Content-Security-Policy"])
    fonts = csp.get("font-src", csp.get("default-src"))
    styles = csp.get("style-src", csp.get("default-src"))
    assert fonts is None or "data:" in fonts, fonts
    assert styles is None or "'unsafe-inline'" in styles, styles


def test_the_csp_check_would_catch_a_tightened_policy():
    assert "data:" not in directives("default-src 'self'; frame-ancestors 'none'")["default-src"]
