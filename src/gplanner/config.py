"""Settings loaded from the environment and .env.

This is the only module that reads secrets. Everything else gets a
``Settings`` object. Secret fields are excluded from ``repr`` so they can't
leak into logs or tracebacks.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import dotenv_values, set_key


class ConfigError(ValueError):
    """A config value is missing or invalid."""


# Overrides where the project lives, for an install that isn't inside the repo.
HOME_ENV = "GPLANNER_HOME"


def project_root() -> Path:
    """The folder holding ``.env``, ``data/`` and ``.cache/``.

    A scheduled run can start in any working directory, so paths don't come
    from the current one. ``GPLANNER_HOME`` wins if set (process environment
    only, since it says where ``.env`` is). Otherwise it's the nearest folder
    above this file with both ``pyproject.toml`` and ``data/``: the repo, for
    an editable install or a ``.venv`` inside it. The working directory is
    the last resort.
    """
    home = os.environ.get(HOME_ENV, "").strip()
    if home:
        return Path(home).expanduser().resolve()
    for folder in Path(__file__).resolve().parents:
        if (folder / "pyproject.toml").is_file() and (folder / "data").is_dir():
            return folder
    return Path.cwd()


@dataclass(frozen=True)
class Settings:
    # Time model (DESIGN.md section 7)
    local_tz: str = "America/New_York"
    server_utc_offset: int = 8
    reset_hour: int = 4
    specialty_respawn_hours: int = 48

    # Secrets. Optional until the milestone that needs them.
    hoyolab_ltuid_v2: str | None = field(default=None, repr=False)
    hoyolab_ltoken_v2: str | None = field(default=None, repr=False)
    hoyolab_ltmid_v2: str | None = field(default=None, repr=False)
    genshin_uid: str | None = field(default=None, repr=False)
    notion_token: str | None = field(default=None, repr=False)

    # Notion page the databases live under, and the data source IDs that
    # init-notion writes. Under Notion API 2025-09-03 pages, queries and
    # relations all address a database's data source, not the database.
    notion_parent_page_id: str | None = None
    notion_ds_characters: str | None = None
    notion_ds_materials: str | None = None
    notion_ds_needs: str | None = None
    notion_ds_daily: str | None = None
    notion_ds_teams: str | None = None
    # Optional: a synced block you made holding the sized map embed (DESIGN.md 6.3).
    notion_map_block_id: str | None = None

    # Weekly meta pipeline (M8: DESIGN.md sections 4.5 and 10)
    meta_url: str | None = None
    meta_token: str | None = field(default=None, repr=False)
    meta_file: str | None = None

    # Exploration guides matched by the guides-match workflow. Unset means
    # meta-n8n/output/guides.json, used only if it's there.
    guides_file: str | None = None
    # Or the app's GET /api/guides/matches, once n8n runs elsewhere. Wins over
    # guides_file. Read with META_TOKEN.
    guides_url: str | None = None

    # Snapshot export (M10: DESIGN.md section 10)
    snapshot_file: str | None = None

    # M11 web app ingest sink (DESIGN.md section 10)
    web_ingest_url: str | None = None
    web_ingest_token: str | None = field(default=None, repr=False)
    # Cloudflare Access service token for the deployed app. Sent only to the
    # WEB_INGEST_URL host (and META_URL when it's the same host).
    cf_access_client_id: str | None = field(default=None, repr=False)
    cf_access_client_secret: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        try:
            ZoneInfo(self.local_tz)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ConfigError(f"LOCAL_TZ is not a known time zone: {self.local_tz!r}") from exc
        if not -12 <= self.server_utc_offset <= 14:
            raise ConfigError(
                f"SERVER_UTC_OFFSET must be between -12 and 14, got {self.server_utc_offset}"
            )
        if not 0 <= self.reset_hour <= 23:
            raise ConfigError(f"RESET_HOUR must be between 0 and 23, got {self.reset_hour}")
        if self.specialty_respawn_hours <= 0:
            raise ConfigError(
                f"SPECIALTY_RESPAWN_HOURS must be positive, got {self.specialty_respawn_hours}"
            )
        if self.meta_url is not None:
            parsed = urlsplit(self.meta_url.strip())
            if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
                raise ConfigError(
                    f"META_URL must be a valid http:// or https:// URL, got {self.meta_url!r}"
                )
        if self.guides_url is not None:
            parsed = urlsplit(self.guides_url.strip())
            if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
                raise ConfigError(
                    f"GUIDES_URL must be a valid http:// or https:// URL, got {self.guides_url!r}"
                )
        if self.web_ingest_url is not None:
            parsed = urlsplit(self.web_ingest_url.strip())
            if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
                raise ConfigError(
                    f"WEB_INGEST_URL must be a valid http:// or https:// URL, "
                    f"got {self.web_ingest_url!r}"
                )
        if (self.cf_access_client_id is None) != (self.cf_access_client_secret is None):
            raise ConfigError(
                "CF_ACCESS_CLIENT_ID and CF_ACCESS_CLIENT_SECRET go together: set both or neither."
            )

    @classmethod
    def load(cls, env: Mapping[str, str | None] | None = None) -> Settings:
        """Build settings from ``env``, or from ``.env`` plus the process environment.

        Process environment variables win over ``.env``. Pass ``env`` explicitly
        in tests so no real ``.env`` is read.
        """
        if env is None:
            env = {**dotenv_values(project_root() / ".env"), **os.environ}

        def text(key: str) -> str | None:
            value = env.get(key)
            if value is None:
                return None
            value = value.strip()
            return value or None

        def integer(key: str, default: int) -> int:
            value = text(key)
            if value is None:
                return default
            try:
                return int(value)
            except ValueError as exc:
                raise ConfigError(f"{key} must be an integer, got {value!r}") from exc

        defaults = cls.__dataclass_fields__
        return cls(
            local_tz=text("LOCAL_TZ") or defaults["local_tz"].default,
            server_utc_offset=integer("SERVER_UTC_OFFSET", defaults["server_utc_offset"].default),
            reset_hour=integer("RESET_HOUR", defaults["reset_hour"].default),
            specialty_respawn_hours=integer(
                "SPECIALTY_RESPAWN_HOURS", defaults["specialty_respawn_hours"].default
            ),
            hoyolab_ltuid_v2=text("HOYOLAB_LTUID_V2"),
            hoyolab_ltoken_v2=text("HOYOLAB_LTOKEN_V2"),
            hoyolab_ltmid_v2=text("HOYOLAB_LTMID_V2"),
            genshin_uid=text("GENSHIN_UID"),
            notion_token=text("NOTION_TOKEN"),
            notion_parent_page_id=text("NOTION_PARENT_PAGE_ID"),
            notion_ds_characters=text("NOTION_DS_CHARACTERS"),
            notion_ds_materials=text("NOTION_DS_MATERIALS"),
            notion_ds_needs=text("NOTION_DS_NEEDS"),
            notion_ds_daily=text("NOTION_DS_DAILY"),
            notion_ds_teams=text("NOTION_DS_TEAMS"),
            notion_map_block_id=text("NOTION_MAP_BLOCK_ID"),
            meta_url=text("META_URL"),
            meta_token=text("META_TOKEN"),
            meta_file=text("META_FILE"),
            guides_file=text("GUIDES_FILE"),
            guides_url=text("GUIDES_URL"),
            snapshot_file=text("SNAPSHOT_FILE"),
            web_ingest_url=text("WEB_INGEST_URL"),
            web_ingest_token=text("WEB_INGEST_TOKEN"),
            cf_access_client_id=text("CF_ACCESS_CLIENT_ID"),
            cf_access_client_secret=text("CF_ACCESS_CLIENT_SECRET"),
        )


def save_env_values(values: Mapping[str, str], path: Path | None = None) -> None:
    """Set keys in ``.env``, keeping every other line as it is.

    init-notion uses this to record data source IDs. Values are written
    unquoted, matching ``.env.example``.
    """
    env_path = path or project_root() / ".env"
    env_path.touch(exist_ok=True)
    for key, value in values.items():
        set_key(env_path, key, value, quote_mode="never")
