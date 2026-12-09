from __future__ import annotations

from pathlib import Path

import pytest
from dotenv import dotenv_values

from gplanner.config import HOME_ENV, ConfigError, Settings, project_root, save_env_values


def test_defaults_match_env_example() -> None:
    s = Settings.load({})
    assert s.local_tz == "America/New_York"
    assert s.server_utc_offset == 8
    assert s.reset_hour == 4
    assert s.specialty_respawn_hours == 48
    assert s.notion_token is None
    assert s.notion_ds_teams is None
    assert s.meta_url is None
    assert s.meta_token is None
    assert s.meta_file is None
    assert s.snapshot_file is None
    assert s.web_ingest_url is None
    assert s.web_ingest_token is None


def test_values_are_read_and_blank_means_unset() -> None:
    s = Settings.load(
        {
            "LOCAL_TZ": "Europe/Berlin",
            "SERVER_UTC_OFFSET": "-5",
            "RESET_HOUR": " 3 ",
            "NOTION_TOKEN": "",
            "NOTION_DS_DAILY": "ds-id",
            "NOTION_MAP_BLOCK_ID": "block-id",
        }
    )
    assert s.local_tz == "Europe/Berlin"
    assert s.server_utc_offset == -5
    assert s.reset_hour == 3
    assert s.notion_token is None
    assert s.notion_ds_daily == "ds-id"
    assert s.notion_map_block_id == "block-id"


@pytest.mark.parametrize(
    "env",
    [
        {"LOCAL_TZ": "Not/AZone"},
        {"SERVER_UTC_OFFSET": "15"},
        {"SERVER_UTC_OFFSET": "eight"},
        {"RESET_HOUR": "24"},
        {"RESET_HOUR": "-1"},
        {"SPECIALTY_RESPAWN_HOURS": "0"},
    ],
)
def test_invalid_values_raise(env: dict[str, str]) -> None:
    with pytest.raises(ConfigError):
        Settings.load(env)


def test_secrets_not_in_repr() -> None:
    s = Settings.load(
        {
            "HOYOLAB_LTUID_V2": "fake-ltuid",
            "HOYOLAB_LTOKEN_V2": "fake-ltoken",
            "HOYOLAB_LTMID_V2": "fake-ltmid",
            "GENSHIN_UID": "fake-uid",
            "NOTION_TOKEN": "fake-notion-token",
            "META_TOKEN": "fake-meta-token",
            "WEB_INGEST_TOKEN": "fake-web-ingest-token",
        }
    )
    text = repr(s)
    for secret in (
        "fake-ltuid",
        "fake-ltoken",
        "fake-ltmid",
        "fake-uid",
        "fake-notion-token",
        "fake-meta-token",
        "fake-web-ingest-token",
    ):
        assert secret not in text


def test_meta_settings_are_read_and_invalid_url_rejected() -> None:
    s = Settings.load(
        {
            "META_URL": " https://meta.example.invalid/meta.json ",
            "META_TOKEN": "tok-123",
            "META_FILE": "meta-n8n/output/meta.json",
        }
    )
    assert s.meta_url == "https://meta.example.invalid/meta.json"
    assert s.meta_token == "tok-123"
    assert s.meta_file == "meta-n8n/output/meta.json"

    blank = Settings.load({"META_URL": "", "META_TOKEN": "  ", "META_FILE": ""})
    assert (blank.meta_url, blank.meta_token, blank.meta_file) == (None, None, None)


@pytest.mark.parametrize("bad_url", ["ftp://example.invalid/meta.json", "https://", "not-a-url"])
def test_invalid_meta_url_raises(bad_url: str) -> None:
    with pytest.raises(ConfigError, match="META_URL"):
        Settings.load({"META_URL": bad_url})


def test_notion_parent_page_and_data_sources_are_read() -> None:
    s = Settings.load(
        {
            "NOTION_PARENT_PAGE_ID": "page-id",
            "NOTION_DS_CHARACTERS": "ds-chars",
            "NOTION_DS_TEAMS": "ds-teams",
        }
    )
    assert s.notion_parent_page_id == "page-id"
    assert s.notion_ds_characters == "ds-chars"
    assert s.notion_ds_materials is None
    assert s.notion_ds_teams == "ds-teams"


def test_env_example_puts_the_web_app_first_and_the_optional_notion_keys_last() -> None:
    env_example = project_root() / ".env.example"
    keys = [
        line.split("=", 1)[0]
        for line in env_example.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#") and "=" in line
    ]
    assert keys.index("WEB_INGEST_URL") == keys.index("GENSHIN_UID") + 1
    assert keys.index("WEB_INGEST_TOKEN") == keys.index("WEB_INGEST_URL") + 1
    assert "SNAPSHOT_FILE" in keys
    notion = [k for k in keys if k.startswith("NOTION_")]
    assert keys[-len(notion) :] == notion
    assert keys.index("NOTION_DS_TEAMS") == keys.index("NOTION_DS_DAILY") + 1
    assert keys[-1] == "NOTION_MAP_BLOCK_ID"


def test_web_ingest_settings_are_read_and_blank_means_unset() -> None:
    s = Settings.load(
        {
            "WEB_INGEST_URL": " http://127.0.0.1:8787 ",
            "WEB_INGEST_TOKEN": " ingest-tok-123 ",
        }
    )
    assert s.web_ingest_url == "http://127.0.0.1:8787"
    assert s.web_ingest_token == "ingest-tok-123"

    url_only = Settings.load({"WEB_INGEST_URL": "https://genshin.example.invalid/api/ingest"})
    assert url_only.web_ingest_url == "https://genshin.example.invalid/api/ingest"
    assert url_only.web_ingest_token is None

    blank = Settings.load({"WEB_INGEST_URL": "   ", "WEB_INGEST_TOKEN": ""})
    assert (blank.web_ingest_url, blank.web_ingest_token) == (None, None)


@pytest.mark.parametrize(
    "bad_url",
    ["ftp://example.invalid/api/ingest", "https://", "http://", "not-a-url", "/api/ingest"],
)
def test_invalid_web_ingest_url_raises(bad_url: str) -> None:
    with pytest.raises(ConfigError, match="WEB_INGEST_URL"):
        Settings.load({"WEB_INGEST_URL": bad_url})


def test_direct_whitespace_web_ingest_url_raises() -> None:
    with pytest.raises(ConfigError, match="WEB_INGEST_URL"):
        Settings(web_ingest_url="   ")


def test_snapshot_file_is_read_and_blank_means_unset() -> None:
    s = Settings.load({"SNAPSHOT_FILE": " out/custom-snapshot.json "})
    assert s.snapshot_file == "out/custom-snapshot.json"
    blank = Settings.load({"SNAPSHOT_FILE": "  "})
    assert blank.snapshot_file is None


def test_save_env_values_sets_keys_and_keeps_other_lines(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("# comment\nNOTION_TOKEN=keep-me\nNOTION_DS_NEEDS=\n", encoding="utf-8")

    save_env_values({"NOTION_DS_NEEDS": "ds-needs", "NOTION_DS_DAILY": "ds-daily"}, env)

    text = env.read_text(encoding="utf-8")
    assert "# comment" in text
    assert "NOTION_TOKEN=keep-me" in text
    assert "NOTION_DS_NEEDS=ds-needs" in text
    assert "NOTION_DS_DAILY=ds-daily" in text
    loaded = Settings.load(dotenv_values(env))
    assert (loaded.notion_ds_needs, loaded.notion_ds_daily) == ("ds-needs", "ds-daily")


def test_project_root_is_the_repo_whatever_the_working_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv(HOME_ENV, raising=False)
    monkeypatch.chdir(tmp_path)
    root = project_root()
    assert (root / "pyproject.toml").is_file()
    assert (root / "data" / "domain_schedule.yaml").is_file()
    assert root != tmp_path


def test_gplanner_home_overrides_the_project_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(HOME_ENV, str(tmp_path))
    assert project_root() == tmp_path.resolve()


def test_save_env_values_defaults_to_the_project_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(HOME_ENV, str(tmp_path))
    monkeypatch.chdir(tmp_path.parent)
    save_env_values({"NOTION_DS_DAILY": "ds-id"})
    assert dotenv_values(tmp_path / ".env") == {"NOTION_DS_DAILY": "ds-id"}
