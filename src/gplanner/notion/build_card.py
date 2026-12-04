"""Character Build Card sync (DESIGN.md section 6.1, M7).

Everything down to the first ``divider`` block is script-owned. Anything below
the divider belongs to you and is never touched. Re-running with nothing changed
makes zero writes.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any

from notion_client import AsyncClient

from gplanner.models import PageBlock
from gplanner.notion.client import call
from gplanner.notion.daily import (
    BodyPlan,
    ExistingBlock,
    block_layout,
    encode_block,
    encode_block_update,
    same_block_content,
)
from gplanner.notion.repo import WRITE_INTERVAL_SECONDS


@dataclass(frozen=True)
class CardPlan:
    name: str
    page_id: str
    body: BodyPlan


def plan_build_card(
    name: str,
    page_id: str,
    desired: Sequence[PageBlock],
    existing: Sequence[ExistingBlock],
) -> CardPlan:
    """Diff a character's Build Card against existing blocks, preserving user notes."""
    if not existing:
        return CardPlan(
            name=name,
            page_id=page_id,
            body=BodyPlan(insert=tuple(encode_block(b) for b in desired), insert_after=None),
        )

    first_divider = next((i for i, e in enumerate(existing) if e.block.kind == "divider"), None)
    if first_divider is None:
        return CardPlan(
            name=name,
            page_id=page_id,
            body=BodyPlan(
                warning=f"{name}: page already has blocks without a Build Card divider, "
                "so its body was left alone."
            ),
        )

    owned = existing[: first_divider + 1]
    if [block_layout(e.block) for e in owned] == [block_layout(b) for b in desired]:
        updates = tuple(
            (e.id, new)
            for e, new in zip(owned, desired, strict=True)
            if not same_block_content(e.block, new)
        )
        return CardPlan(name=name, page_id=page_id, body=BodyPlan(updates=updates))

    return CardPlan(
        name=name,
        page_id=page_id,
        body=BodyPlan(
            insert=tuple(encode_block(b) for b in desired),
            insert_after=owned[-1].id,
            trash=tuple(e.id for e in owned),
        ),
    )


async def apply_build_cards(
    notion: AsyncClient,
    plans: Sequence[CardPlan],
    *,
    sleep: Callable[[float], Awaitable[Any]],
    interval: float = WRITE_INTERVAL_SECONDS,
) -> None:
    """Apply all non-empty Build Card plans, paced under Notion's rate limit."""
    first = True

    async def pace() -> None:
        nonlocal first
        if not first:
            await sleep(interval)
        first = False

    for plan in plans:
        body = plan.body
        if not body.writes:
            continue
        for block_id, block in body.updates:
            await pace()
            await call(
                f"Update {plan.name} build card block",
                notion.blocks.update(block_id=block_id, **encode_block_update(block)),
            )
        if body.insert:
            await pace()
            append_kwargs: dict[str, Any] = {
                "block_id": plan.page_id,
                "children": list(body.insert),
            }
            if body.insert_after is not None:
                append_kwargs["after"] = body.insert_after
            await call(
                f"Write {plan.name} build card",
                notion.blocks.children.append(**append_kwargs),
            )
        for block_id in body.trash:
            await pace()
            await call(
                f"Trash old {plan.name} build card block",
                notion.blocks.delete(block_id=block_id),
            )
