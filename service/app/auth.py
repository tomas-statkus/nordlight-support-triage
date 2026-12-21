"""Reviewer authentication and CSRF protection.

HTTP Basic with one shared password, REVIEW_PASSWORD. Every route that shows or changes customer
data depends on `require_reviewer`; tests/test_auth.py calls every route without credentials and
fails if one that isn't on its public list answers. Basic sends the password with every request,
so production needs HTTPS (Container Apps ingress, Part J).

- No password configured: 503, never an open page (fail closed).
- The password is compared with secrets.compare_digest, in constant time, so response timing
  doesn't reveal how many leading characters were right.
- The user name isn't checked; it's recorded as the reviewer in `reviews`.

CSRF. A browser resends Basic credentials to the site automatically, including on a form that
another site submits, so the review form carries a token another site can't produce:
HMAC-SHA256(key, user + ticket id), with the key derived from REVIEW_PASSWORD. Without the password
it can't be forged; it survives restarts and works across replicas, with no session store.
Requests a browser marks as cross-site are refused as well. Sec-Fetch-Site decides when it's
present: the browser sets it and no page can, so it's reliable even when Origin is "null" (which a
browser sends on a same-origin form post if the page's Referrer-Policy is no-referrer). Origin is
the fallback for clients without Sec-Fetch-Site, and there "null" proves nothing, so it's refused.
The JSON endpoints need no token: an HTML form can't send Content-Type application/json, and
FastAPI refuses other content types for a JSON body.
"""

import hashlib
import hmac
import secrets
from typing import Annotated
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBasic, HTTPBasicCredentials, HTTPBearer

from app.config import Settings, get_settings

REALM = "Nordlight review"
_basic = HTTPBasic(realm=REALM, auto_error=False)  # auto_error=False: we choose 401 or 503 ourselves

SAME_SITE_FETCH = {"same-origin", "none"}  # "none": typed in the address bar, a bookmark


def _password(settings: Settings) -> bytes:
    if settings.review_password is None:
        raise HTTPException(status_code=503, detail="Reviewer access is not configured (REVIEW_PASSWORD)")
    return settings.review_password.get_secret_value().encode("utf-8")


def require_reviewer(
    credentials: Annotated[HTTPBasicCredentials | None, Depends(_basic)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> str:
    """The reviewer's name (the Basic user name) if the password is right; 401 otherwise."""
    expected = _password(settings)
    if credentials is None or not secrets.compare_digest(credentials.password.encode("utf-8"), expected):
        raise HTTPException(
            status_code=401, detail="Reviewer password required", headers={"WWW-Authenticate": f'Basic realm="{REALM}"'}
        )
    return credentials.username.strip() or "reviewer"


Reviewer = Annotated[str, Depends(require_reviewer)]


# -- the agent token (Part Q) ---------------------------------------------------------------------------------
# A Bearer token for the three /agent/ routes only (knowledge-base search, a new ticket, a ticket's status): the
# MCP server and the agent use it. It can't review, send or read a ticket's text, which the review password can.
# Not set in Azure, so production has no agent access (503).
_bearer = HTTPBearer(auto_error=False)


def require_agent(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    """Passes if the Bearer token is AGENT_API_TOKEN; 401 otherwise, 503 when it isn't configured."""
    if settings.agent_api_token is None:
        raise HTTPException(status_code=503, detail="Agent access is not configured (AGENT_API_TOKEN)")
    expected = settings.agent_api_token.get_secret_value().encode("utf-8")
    if credentials is None or not secrets.compare_digest(credentials.credentials.encode("utf-8"), expected):
        raise HTTPException(status_code=401, detail="Agent token required", headers={"WWW-Authenticate": "Bearer"})


Agent = Depends(require_agent)


def _csrf_key(settings: Settings) -> bytes:
    return hmac.new(_password(settings), b"nordlight review csrf v1", hashlib.sha256).digest()


def csrf_token(settings: Settings, reviewer: str, ticket_id: UUID) -> str:
    """The token for one reviewer's form for one ticket."""
    return hmac.new(_csrf_key(settings), f"{reviewer}\n{ticket_id}".encode(), hashlib.sha256).hexdigest()


def check_csrf(request: Request, settings: Settings, reviewer: str, ticket_id: UUID, token: str) -> None:
    """403 unless the token is this reviewer's for this ticket and the request isn't cross-site."""
    fetch_site = request.headers.get("sec-fetch-site")
    origin = request.headers.get("origin")
    if fetch_site is not None:
        same_site = fetch_site in SAME_SITE_FETCH
    else:  # an older browser or a script: fall back to Origin, if it sent one
        same_site = origin is None or urlsplit(origin).netloc == request.url.netloc
    if not same_site:
        raise HTTPException(status_code=403, detail="Cross-site request refused")
    if not secrets.compare_digest(token.encode(), csrf_token(settings, reviewer, ticket_id).encode()):
        raise HTTPException(status_code=403, detail="Invalid form token; reload the review page")


# Sent on every response (main.py middleware). The review page shows customer data and has buttons
# that change it: no framing (clickjacking), no caching, no MIME sniffing.
SECURITY_HEADERS = {
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "frame-ancestors 'none'",
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    # same-origin, not no-referrer: no-referrer makes browsers send "Origin: null" on the review
    # form's own posts. Other sites still get no referrer (no ticket ids in their logs).
    "Referrer-Policy": "same-origin",
}
