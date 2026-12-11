"""Cloudflare Access service-token headers for calls to the deployed app.

Access sits in front of the app's hostname. A machine gets through with its
service token, sent as two headers. Without them, or with a wrong pair, Access
answers with a redirect to its login page or a 403, never with the app's JSON.
Calls to the app therefore never follow redirects, and both answers become one
clear message instead of a confusing HTML page.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from gplanner.config import Settings

CLIENT_ID_HEADER = "CF-Access-Client-Id"
CLIENT_SECRET_HEADER = "CF-Access-Client-Secret"

ACCESS_REFUSED = (
    "Cloudflare Access refused the service token: "
    "check CF_ACCESS_CLIENT_ID and CF_ACCESS_CLIENT_SECRET"
)

_REDIRECTS = frozenset({301, 302, 303, 307, 308})


def _host(url: str | None) -> str | None:
    if not url:
        return None
    parsed = urlsplit(url.strip())
    return parsed.netloc.lower() or None


def access_headers(settings: Settings, url: str | None = None) -> dict[str, str]:
    """The service-token headers for ``url``, or none.

    They're only sent to the ``WEB_INGEST_URL`` host, so a ``META_URL`` somewhere
    else never sees the secret. ``url=None`` means the app itself.
    """
    if settings.cf_access_client_id is None or settings.cf_access_client_secret is None:
        return {}
    app_host = _host(settings.web_ingest_url)
    if app_host is None:
        return {}
    if url is not None and _host(url) != app_host:
        return {}
    return {
        CLIENT_ID_HEADER: settings.cf_access_client_id,
        CLIENT_SECRET_HEADER: settings.cf_access_client_secret,
    }


def is_access_refusal(status: int) -> bool:
    """A redirect (to Access's login page) or a 403: the service token didn't get through."""
    return status in _REDIRECTS or status == 403


def redact(text: str, *secrets: str | None) -> str:
    """``text`` with every given secret replaced."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, "<redacted>")
    return text
