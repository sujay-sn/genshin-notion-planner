"""HTTP ingest client for pushing ``snapshot.json`` to the M11 web app (POST /api/ingest)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import aiohttp

from gplanner.config import Settings
from gplanner.web.access import ACCESS_REFUSED, access_headers, is_access_refusal, redact

HEADERS = {
    "User-Agent": "gplanner/0.1",
    "Accept": "application/json",
    "Content-Type": "application/json",
}

_RETRYABLE_STATUSES = frozenset({429, 500, 502, 503, 504})
_REQUIRED_STR_KEYS = ("generated_at", "server_day", "title")
_REQUIRED_SEQ_KEYS = ("teams", "characters", "materials", "warnings")
_DETAIL_LIMIT = 200


class WebIngestError(Exception):
    """Raised on web ingest configuration, validation, auth, HTTP, or transport failure."""


@dataclass(frozen=True)
class IngestResult:
    snapshot_id: str | None
    server_day: str
    schema_version: int
    ingested_at: str | None = None
    warnings: tuple[str, ...] = ()


def resolve_ingest_url(url: str) -> str:
    """Validate and normalize ``WEB_INGEST_URL`` to the ``/api/ingest`` endpoint."""
    if not isinstance(url, str) or not url.strip():
        raise WebIngestError("WEB_INGEST_URL must be a non-empty http:// or https:// URL.")
    stripped = url.strip()
    parsed = urlsplit(stripped)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise WebIngestError(f"WEB_INGEST_URL must be a valid http:// or https:// URL, got {url!r}")
    if parsed.path in ("", "/"):
        return urlunsplit((parsed.scheme, parsed.netloc, "/api/ingest", parsed.query, ""))
    return stripped


def validate_snapshot_payload(payload: Any) -> Mapping[str, Any]:
    """Validate that ``payload`` matches the top-level ``snapshot.json`` v1 contract."""
    if not isinstance(payload, Mapping):
        raise WebIngestError("snapshot payload must be a JSON object.")

    schema_version = payload.get("schema_version")
    if type(schema_version) is not int or schema_version != 1:
        raise WebIngestError(f"snapshot schema_version must be 1, got {schema_version!r}.")

    for key in _REQUIRED_STR_KEYS:
        if key not in payload:
            raise WebIngestError(f"snapshot payload is missing required key {key!r}.")
        value = payload[key]
        if not isinstance(value, str) or not value.strip():
            raise WebIngestError(f"snapshot {key!r} must be a non-empty string.")

    if "resin_plan" not in payload:
        raise WebIngestError("snapshot payload is missing required key 'resin_plan'.")
    if not isinstance(payload["resin_plan"], Mapping):
        raise WebIngestError("snapshot 'resin_plan' must be a JSON object.")

    for key in _REQUIRED_SEQ_KEYS:
        if key not in payload:
            raise WebIngestError(f"snapshot payload is missing required key {key!r}.")
        if not isinstance(payload[key], list | tuple):
            raise WebIngestError(f"snapshot {key!r} must be a JSON array.")

    return payload


def load_snapshot_file(path: Path) -> dict[str, Any]:
    """Read and validate a UTF-8 ``snapshot.json`` file from ``path``."""
    try:
        raw_text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise WebIngestError(f"cannot read snapshot file {path}: {exc}") from None
    try:
        decoded = json.loads(raw_text)
    except ValueError as exc:
        raise WebIngestError(f"invalid JSON in snapshot file {path}: {exc}") from None
    validate_snapshot_payload(decoded)
    return dict(decoded)


class WebIngestApi:
    """Async HTTP client that pushes ``snapshot.json`` to ``POST /api/ingest``."""

    def __init__(
        self,
        url: str,
        *,
        token: str,
        timeout_seconds: float = 15.0,
        max_retries: int = 2,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        access: Mapping[str, str] | None = None,
    ) -> None:
        self._url = resolve_ingest_url(url)
        # Cloudflare Access service-token headers, when the app is deployed.
        self._access = dict(access or {})
        if not isinstance(token, str) or not token.strip():
            raise WebIngestError("WEB_INGEST_TOKEN is required and must not be blank.")
        if max_retries < 0:
            raise WebIngestError("max_retries must be non-negative.")
        if timeout_seconds <= 0:
            raise WebIngestError("timeout_seconds must be positive.")
        self._token = token.strip()
        self._timeout = aiohttp.ClientTimeout(total=timeout_seconds)
        self._max_retries = max_retries
        self._sleep = sleep
        self._session: aiohttp.ClientSession | None = None

    def __repr__(self) -> str:
        return f"WebIngestApi(url={self._url!r})"

    def _redact(self, text: str) -> str:
        return redact(text, self._token, *self._access.values())

    def _format_http_detail(self, raw_body: str) -> str:
        detail = raw_body
        if raw_body.strip():
            try:
                parsed = json.loads(raw_body)
            except ValueError:
                parsed = None
            if isinstance(parsed, Mapping):
                for key in ("error", "message", "detail"):
                    val = parsed.get(key)
                    if isinstance(val, str) and val.strip():
                        detail = val
                        break
        cleaned = self._redact(" ".join(detail.split()))
        if len(cleaned) > _DETAIL_LIMIT:
            return cleaned[: _DETAIL_LIMIT - 3] + "..."
        return cleaned

    async def __aenter__(self) -> WebIngestApi:
        headers = {**HEADERS, **self._access, "Authorization": f"Bearer {self._token}"}
        self._session = aiohttp.ClientSession(timeout=self._timeout, headers=headers)
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def ingest_snapshot(self, payload: Mapping[str, Any]) -> IngestResult:
        """Validate ``payload`` and POST it to the ingest endpoint with bounded retries."""
        validate_snapshot_payload(payload)
        assert self._session is not None, "use WebIngestApi as an async context manager"

        try:
            body_json = json.dumps(dict(payload), ensure_ascii=False)
        except (TypeError, ValueError) as exc:
            raise WebIngestError(
                f"snapshot payload is not JSON-serializable: {self._redact(str(exc))}"
            ) from None

        for attempt in range(self._max_retries + 1):
            try:
                # Never follow a redirect: from Access it leads to a login page.
                async with self._session.post(
                    self._url, data=body_json, allow_redirects=False
                ) as response:
                    status = response.status
                    if is_access_refusal(status):
                        raise WebIngestError(f"web ingest: {ACCESS_REFUSED} (HTTP {status})")
                    if status in (200, 201):
                        raw_text = await response.text(errors="replace")
                        try:
                            parsed = json.loads(raw_text)
                        except ValueError as exc:
                            detail = self._redact(f"{type(exc).__name__}: {exc}")
                            raise WebIngestError(
                                f"web ingest: invalid JSON response ({detail})"
                            ) from None
                        if not isinstance(parsed, Mapping):
                            raise WebIngestError("web ingest: response is not a JSON object.")
                        return _parse_ingest_result(parsed, fallback_day=str(payload["server_day"]))

                    raw_error = await response.text(errors="replace")
                    detail = self._format_http_detail(raw_error)
                    msg = (
                        f"web ingest: HTTP {status}: {detail}"
                        if detail
                        else f"web ingest: HTTP {status}"
                    )
                    if status in _RETRYABLE_STATUSES and attempt < self._max_retries:
                        await self._sleep(0.5 * (2**attempt))
                        continue
                    raise WebIngestError(msg)
            except (aiohttp.ClientError, TimeoutError) as exc:
                detail = self._redact(f"{type(exc).__name__}: {exc}")
                if attempt < self._max_retries:
                    await self._sleep(0.5 * (2**attempt))
                    continue
                raise WebIngestError(f"web ingest: {detail}") from None

        raise WebIngestError("web ingest: exhausted retries")  # pragma: no cover


def _parse_ingest_result(body: Mapping[str, Any], *, fallback_day: str) -> IngestResult:
    snapshot_id = body.get("snapshot_id")
    if snapshot_id is not None and not isinstance(snapshot_id, str):
        snapshot_id = str(snapshot_id)

    raw_day = body.get("server_day")
    server_day = raw_day if isinstance(raw_day, str) and raw_day.strip() else fallback_day

    raw_version = body.get("schema_version")
    schema_version = raw_version if type(raw_version) is int else 1

    ingested_at = body.get("ingested_at")
    if ingested_at is not None and not isinstance(ingested_at, str):
        ingested_at = str(ingested_at)

    raw_warnings = body.get("warnings")
    warnings = tuple(str(w) for w in raw_warnings) if isinstance(raw_warnings, list | tuple) else ()

    return IngestResult(
        snapshot_id=snapshot_id,
        server_day=server_day,
        schema_version=schema_version,
        ingested_at=ingested_at,
        warnings=warnings,
    )


async def push_snapshot(
    settings: Settings,
    payload: Mapping[str, Any],
    *,
    timeout_seconds: float = 15.0,
    max_retries: int = 2,
) -> IngestResult:
    """Push ``payload`` using ``settings.web_ingest_url`` and ``settings.web_ingest_token``."""
    if settings.web_ingest_url is None:
        raise WebIngestError("WEB_INGEST_URL is not set.")
    if settings.web_ingest_token is None or not settings.web_ingest_token.strip():
        raise WebIngestError("WEB_INGEST_TOKEN is not set.")
    async with WebIngestApi(
        settings.web_ingest_url,
        token=settings.web_ingest_token,
        timeout_seconds=timeout_seconds,
        max_retries=max_retries,
        access=access_headers(settings),
    ) as api:
        return await api.ingest_snapshot(payload)
