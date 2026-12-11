"""Loader, HTTP client, and atomic version cache for weekly ``meta.json`` (M8)."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import aiohttp

from gplanner.config import Settings, project_root
from gplanner.meta.schema import VERSION_RE, MetaData, MetaSchemaError, parse_meta
from gplanner.web.access import ACCESS_REFUSED, access_headers, is_access_refusal, redact

HEADERS = {"User-Agent": "gplanner/0.1", "Accept": "application/json"}
DEFAULT_LOCAL_META_REL = Path("meta-n8n") / "output" / "meta.json"

FetchMeta = Callable[[], Awaitable[Mapping[str, Any]]]


class MetaError(Exception):
    """Raised when fetching or reading cached meta data fails."""


@dataclass(frozen=True)
class MetaResult:
    data: MetaData | None
    # "file", "fetched", "cached", "old cache", or None when there's no data.
    source: str | None
    warnings: tuple[str, ...] = ()


def default_cache_dir() -> Path:
    return project_root() / ".cache" / "meta"


class MetaApi:
    """Fetches ``meta.json`` from an HTTP endpoint, optionally with a bearer token."""

    def __init__(
        self,
        url: str,
        *,
        token: str | None = None,
        timeout_seconds: float = 20.0,
        access: Mapping[str, str] | None = None,
    ) -> None:
        self._url = url.strip()
        self._token = token.strip() if token else None
        # Cloudflare Access service-token headers, only when META_URL is the app.
        self._access = dict(access or {})
        self._timeout = aiohttp.ClientTimeout(total=timeout_seconds)
        self._session: aiohttp.ClientSession | None = None

    def _redact(self, text: str) -> str:
        return redact(text, self._token, *self._access.values())

    async def __aenter__(self) -> MetaApi:
        headers = {**HEADERS, **self._access}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        self._session = aiohttp.ClientSession(timeout=self._timeout, headers=headers)
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._session is not None:
            await self._session.close()

    async def __call__(self) -> Mapping[str, Any]:
        assert self._session is not None, "use MetaApi as an async context manager"
        try:
            # Never follow a redirect: from Access it leads to a login page.
            async with self._session.get(self._url, allow_redirects=False) as response:
                if self._access and is_access_refusal(response.status):
                    raise MetaError(f"meta endpoint: {ACCESS_REFUSED} (HTTP {response.status})")
                if response.status != 200:
                    raise MetaError(f"meta endpoint: HTTP {response.status}")
                body = await response.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            detail = self._redact(f"{type(exc).__name__}: {exc}")
            raise MetaError(f"meta endpoint: {detail}") from None
        if not isinstance(body, dict):
            raise MetaError("meta endpoint: response is not a JSON object")
        return body


# Cache


def _read_cached(folder: Path) -> MetaData:
    try:
        raw = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
        return parse_meta(raw)
    except (OSError, ValueError, MetaSchemaError) as exc:
        raise MetaError(f"cache {folder.name}/meta.json unreadable: {exc}") from None


def _write_cache(cache_dir: Path, version: str, raw: Mapping[str, Any]) -> None:
    """Write the version's folder in one step so a half-written cache never exists."""
    if (
        "\n" in version
        or "\r" in version
        or not VERSION_RE.fullmatch(version)
        or version in (".", "..")
    ):
        raise MetaError(f"unsafe cache version {version!r}")
    cache_dir.mkdir(parents=True, exist_ok=True)
    resolved_cache = cache_dir.resolve()
    target = cache_dir / version
    resolved_target = target.resolve()
    if resolved_target.parent != resolved_cache:
        raise MetaError(f"unsafe cache target path for version {version!r}")
    staging = Path(tempfile.mkdtemp(prefix=".partial-", dir=cache_dir))
    try:
        (staging / "meta.json").write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        if target.exists():
            shutil.rmtree(target)
        os.replace(staging, target)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def cached_versions(cache_dir: Path) -> list[Path]:
    """Complete cached versions, newest first."""
    if not cache_dir.is_dir():
        return []
    resolved_cache = cache_dir.resolve()
    folders = [
        folder
        for folder in cache_dir.iterdir()
        if folder.is_dir()
        and folder.name not in (".", "..")
        and VERSION_RE.fullmatch(folder.name)
        and folder.resolve().parent == resolved_cache
        and (folder / "meta.json").is_file()
    ]
    return sorted(folders, key=lambda folder: folder.stat().st_mtime, reverse=True)


def _fallback(cache_dir: Path, problem: str, *, skip: str | None = None) -> MetaResult:
    warnings = [problem]
    for folder in cached_versions(cache_dir):
        if folder.name == skip:
            continue
        try:
            data = _read_cached(folder)
        except MetaError as exc:
            warnings.append(str(exc))
            continue
        warnings.append(f"Using meta data from an older cache (version {folder.name}).")
        return MetaResult(data, "old cache", tuple(warnings))
    warnings.append("No cached meta data available.")
    return MetaResult(None, None, tuple(warnings))


def _cache_matches(cache_file: Path, raw: Mapping[str, Any]) -> bool:
    if not cache_file.is_file():
        return False
    try:
        cached_raw = json.loads(cache_file.read_text(encoding="utf-8"))
        parse_meta(cached_raw)
    except (OSError, ValueError, MetaSchemaError):
        return False
    return cached_raw == raw


async def load_meta(
    cache_dir: Path,
    *,
    fetch: FetchMeta | None = None,
    meta_file: Path | None = None,
    dry_run: bool = False,
) -> MetaResult:
    """Load, validate, and cache ``meta.json``, falling back to cached versions on error."""
    if meta_file is not None:
        try:
            raw = json.loads(meta_file.read_text(encoding="utf-8"))
            data = parse_meta(raw)
        except (OSError, ValueError, MetaSchemaError) as exc:
            return _fallback(cache_dir, f"Meta: {meta_file}: {exc}")
        target_file = cache_dir / data.version / "meta.json"
        if not dry_run and not _cache_matches(target_file, raw):
            _write_cache(cache_dir, data.version, raw)
        return MetaResult(data, "file")

    if fetch is not None:
        try:
            raw = await fetch()
            data = parse_meta(raw)
        except (MetaError, MetaSchemaError) as exc:
            return _fallback(cache_dir, f"Meta: {exc}")
        target_file = cache_dir / data.version / "meta.json"
        if _cache_matches(target_file, raw):
            return MetaResult(data, "cached")
        if not dry_run:
            _write_cache(cache_dir, data.version, raw)
        return MetaResult(data, "fetched")

    return _fallback(cache_dir, "Meta: neither META_FILE nor META_URL is configured.")


async def load_meta_from_settings(
    settings: Settings,
    cache_dir: Path | None = None,
    *,
    file_override: Path | None = None,
    dry_run: bool = False,
) -> MetaResult:
    """Load ``meta.json`` from CLI override, ``META_FILE``, ``META_URL``, or local default."""
    target_cache = default_cache_dir() if cache_dir is None else cache_dir
    if file_override is not None:
        resolved = file_override.expanduser().resolve()
        return await load_meta(target_cache, meta_file=resolved, dry_run=dry_run)
    if settings.meta_file is not None:
        raw_path = Path(settings.meta_file).expanduser()
        resolved = raw_path if raw_path.is_absolute() else project_root() / raw_path
        return await load_meta(target_cache, meta_file=resolved, dry_run=dry_run)
    if settings.meta_url is not None:
        async with MetaApi(
            settings.meta_url,
            token=settings.meta_token,
            access=access_headers(settings, settings.meta_url),
        ) as api:
            return await load_meta(target_cache, fetch=api, dry_run=dry_run)
    default_meta = project_root() / DEFAULT_LOCAL_META_REL
    if default_meta.is_file():
        return await load_meta(target_cache, meta_file=default_meta, dry_run=dry_run)
    return await load_meta(target_cache, dry_run=dry_run)
