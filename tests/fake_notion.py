"""An in-memory stand-in for notion_client.AsyncClient.

It keeps data source schemas and pages, so a test can run init-notion or a
roster sync, then read back exactly what a real query would return and run
again. Every call is recorded, which is how the tests check that a second run
makes zero writes and that your properties never appear in a payload.

It mimics the awkward parts the docs leave open (DESIGN.md section 6.1): the
reverse side of a dual relation gets Notion's own name, not the one asked for,
and a create response can leave out the data source list.
"""

from __future__ import annotations

import itertools
from typing import Any

import httpx
from notion_client.errors import APIErrorCode, APIResponseError

WRITE_METHODS = {
    "databases.create",
    "data_sources.update",
    "pages.create",
    "pages.update",
    "blocks.children.append",
    "blocks.update",
    "blocks.delete",
}


def not_found(what: str) -> APIResponseError:
    return APIResponseError(
        APIErrorCode.ObjectNotFound, 404, f"Could not find {what}.", httpx.Headers(), ""
    )


def _prop_type(config: dict[str, Any]) -> str:
    (prop_type,) = (k for k in config if k not in ("name", "type", "id"))
    return prop_type


def _empty(prop_type: str) -> Any:
    return {
        "title": [],
        "rich_text": [],
        "multi_select": [],
        "checkbox": False,
    }.get(prop_type)


def _to_read(prop_type: str, written: Any) -> dict[str, Any]:
    """A written property value as a query would return it."""
    if prop_type in ("title", "rich_text"):
        value: Any = [{"plain_text": part["text"]["content"]} for part in written]
    else:
        value = written
    return {"type": prop_type, prop_type: value}


class _Databases:
    def __init__(self, fake: FakeNotion) -> None:
        self.fake = fake

    async def create(self, **kwargs: Any) -> dict[str, Any]:
        self.fake.record("databases.create", kwargs)
        db_id = f"db-{next(self.fake.ids)}"
        ds_id = f"ds-{next(self.fake.ids)}"
        title = kwargs["title"][0]["text"]["content"]
        properties = {}
        for name, config in kwargs["initial_data_source"]["properties"].items():
            prop_type = _prop_type(config)
            properties[name] = {"type": prop_type, prop_type: config[prop_type]}
            if prop_type == "relation" and config["relation"]["type"] == "dual_property":
                # The docs don't say whether synced_property_name is honoured on
                # create. By default the fake gives Notion's own name instead.
                target = self.fake.sources[config["relation"]["data_source_id"]]
                synced = config["relation"]["dual_property"].get("synced_property_name")
                reverse = synced if self.fake.honor_synced_name else None
                target["properties"][reverse or f"Related to {title} ({name})"] = {
                    "type": "relation",
                    "relation": {"data_source_id": ds_id, "type": "dual_property"},
                }
        self.fake.sources[ds_id] = {"title": title, "properties": properties}
        self.fake.databases_by_id[db_id] = ds_id
        if self.fake.partial_create:
            return {"object": "database", "id": db_id}
        return {"object": "database", "id": db_id, "data_sources": [{"id": ds_id, "name": title}]}

    async def retrieve(self, database_id: str) -> dict[str, Any]:
        self.fake.record("databases.retrieve", {"database_id": database_id})
        ds_id = self.fake.databases_by_id[database_id]
        return {"object": "database", "id": database_id, "data_sources": [{"id": ds_id}]}


class _DataSources:
    def __init__(self, fake: FakeNotion) -> None:
        self.fake = fake

    def _source(self, data_source_id: str) -> dict[str, Any]:
        if data_source_id not in self.fake.sources:
            raise not_found(f"data source with ID: {data_source_id}")
        return self.fake.sources[data_source_id]

    async def retrieve(self, data_source_id: str) -> dict[str, Any]:
        self.fake.record("data_sources.retrieve", {"data_source_id": data_source_id})
        source = self._source(data_source_id)
        return {"object": "data_source", "id": data_source_id, "properties": source["properties"]}

    async def update(self, data_source_id: str, properties: dict[str, Any]) -> dict[str, Any]:
        self.fake.record(
            "data_sources.update", {"data_source_id": data_source_id, "properties": properties}
        )
        source = self._source(data_source_id)
        for name, config in properties.items():
            if set(config) == {"name"}:
                source["properties"][config["name"]] = source["properties"].pop(name)
            else:
                prop_type = _prop_type(config)
                source["properties"][name] = {"type": prop_type, prop_type: config[prop_type]}
        return {"object": "data_source", "id": data_source_id}

    async def query(self, data_source_id: str, start_cursor: str | None = None) -> dict[str, Any]:
        self.fake.record("data_sources.query", {"data_source_id": data_source_id})
        self._source(data_source_id)
        pages = [
            p
            for p in self.fake.pages_by_id.values()
            if p["data_source_id"] == data_source_id and not p.get("in_trash")
        ]
        return {"results": pages, "has_more": False, "next_cursor": None}


class _Pages:
    def __init__(self, fake: FakeNotion) -> None:
        self.fake = fake

    async def create(
        self,
        parent: dict[str, Any],
        properties: dict[str, Any],
        children: list[dict[str, Any]] | None = None,
        icon: dict[str, Any] | None = None,
        cover: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"parent": parent, "properties": properties}
        if children is not None:
            payload["children"] = children
        if icon is not None:
            payload["icon"] = icon
        if cover is not None:
            payload["cover"] = cover
        self.fake.record("pages.create", payload)
        ds_id = parent["data_source_id"]
        schema = self.fake.sources[ds_id]["properties"]
        page_id = f"page-{next(self.fake.ids)}"
        stored = {
            name: {"type": p["type"], p["type"]: _empty(p["type"])} for name, p in schema.items()
        }
        page = {
            "id": page_id,
            "data_source_id": ds_id,
            "properties": stored,
            "icon": icon,
            "cover": cover,
        }
        self.fake.pages_by_id[page_id] = page
        self.fake.write_props(page, properties)
        self.fake.children[page_id] = [self.fake.stored_block(b) for b in children or ()]
        return {"object": "page", "id": page_id}

    async def update(
        self,
        page_id: str,
        properties: dict[str, Any] | None = None,
        in_trash: bool | None = None,
        icon: dict[str, Any] | None = None,
        cover: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"page_id": page_id}
        if properties is not None:
            payload["properties"] = properties
        if in_trash is not None:
            payload["in_trash"] = in_trash
        if icon is not None:
            payload["icon"] = icon
        if cover is not None:
            payload["cover"] = cover
        self.fake.record("pages.update", payload)
        page = self.fake.pages_by_id[page_id]
        self.fake.write_props(page, properties or {})
        if in_trash is not None:
            page["in_trash"] = in_trash
        if icon is not None:
            page["icon"] = icon
        if cover is not None:
            page["cover"] = cover
        return {"object": "page", "id": page_id}


def _read_rich_text(parts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Written rich text as a listing returns it: plain_text and href."""
    read = []
    for part in parts:
        link = part["text"].get("link")
        read.append({"plain_text": part["text"]["content"], "href": link["url"] if link else None})
    return read


class _BlockChildren:
    def __init__(self, fake: FakeNotion) -> None:
        self.fake = fake

    async def list(self, block_id: str, start_cursor: str | None = None) -> dict[str, Any]:
        self.fake.record("blocks.children.list", {"block_id": block_id})
        blocks = [b for b in self.fake.children.get(block_id, []) if not b.get("in_trash")]
        return {"results": blocks, "has_more": False, "next_cursor": None}

    async def append(
        self, block_id: str, children: list[dict[str, Any]], after: str | None = None
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"block_id": block_id, "children": children}
        if after is not None:
            payload["after"] = after
        self.fake.record("blocks.children.append", payload)
        existing = self.fake.children.setdefault(block_id, [])
        index = len(existing)
        if after is not None:
            index = next(i for i, b in enumerate(existing) if b["id"] == after) + 1
        existing[index:index] = [self.fake.stored_block(b) for b in children]
        return {"object": "list", "results": []}


class _Blocks:
    def __init__(self, fake: FakeNotion) -> None:
        self.fake = fake
        self.children = _BlockChildren(fake)

    async def update(self, block_id: str, **kwargs: Any) -> dict[str, Any]:
        self.fake.record("blocks.update", {"block_id": block_id, **kwargs})
        block = self.fake.block(block_id)
        for key, value in kwargs.items():
            if key == "in_trash":
                block["in_trash"] = value
                continue
            body = block[key]
            for name, field_value in value.items():
                body[name] = _read_rich_text(field_value) if name == "rich_text" else field_value
        return {"object": "block", "id": block_id}

    async def delete(self, block_id: str) -> dict[str, Any]:
        self.fake.record("blocks.delete", {"block_id": block_id})
        self.fake.block(block_id)["in_trash"] = True
        return {"object": "block", "id": block_id}


class FakeNotion:
    def __init__(self, *, partial_create: bool = False, honor_synced_name: bool = False) -> None:
        self.partial_create = partial_create
        self.honor_synced_name = honor_synced_name
        self.ids = itertools.count(1)
        self.sources: dict[str, dict[str, Any]] = {}
        self.databases_by_id: dict[str, str] = {}
        self.pages_by_id: dict[str, dict[str, Any]] = {}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.databases = _Databases(self)
        self.data_sources = _DataSources(self)
        self.pages = _Pages(self)
        self.blocks = _Blocks(self)
        # Page ID -> its top-level blocks, as a listing returns them.
        self.children: dict[str, list[dict[str, Any]]] = {}
        self.closed = False

    def record(self, method: str, payload: dict[str, Any]) -> None:
        self.calls.append((method, payload))

    def writes(self) -> list[tuple[str, dict[str, Any]]]:
        return [call for call in self.calls if call[0] in WRITE_METHODS]

    def write_props(self, page: dict[str, Any], properties: dict[str, Any]) -> None:
        for name, value in properties.items():
            (prop_type,) = value
            page["properties"][name] = _to_read(prop_type, value[prop_type])

    def stored_block(self, written: dict[str, Any]) -> dict[str, Any]:
        kind = written["type"]
        body = dict(written[kind])
        if "rich_text" in body:
            body["rich_text"] = _read_rich_text(body["rich_text"])
        return {"id": f"block-{next(self.ids)}", "type": kind, kind: body}

    def block(self, block_id: str) -> dict[str, Any]:
        for blocks in self.children.values():
            for block in blocks:
                if block["id"] == block_id:
                    return block
        raise not_found(f"block with ID: {block_id}")

    def visible_blocks(self, page_id: str) -> list[dict[str, Any]]:
        return [b for b in self.children.get(page_id, []) if not b.get("in_trash")]

    def set_property(self, page_id: str, name: str, written: dict[str, Any]) -> None:
        """Change a page the way you would in Notion, without recording a call."""
        self.write_props(self.pages_by_id[page_id], {name: written})

    def add_source(self, title: str, properties: dict[str, str]) -> str:
        """A data source with the given property names and types, for --check tests."""
        ds_id = f"ds-{next(self.ids)}"
        self.sources[ds_id] = {
            "title": title,
            "properties": {name: {"type": t, t: {}} for name, t in properties.items()},
        }
        return ds_id

    async def aclose(self) -> None:
        self.closed = True
