"""What the calculator is asked for each character you're building.

Pure: works on ``BuildTarget`` values read from Notion and returns
``CostRequest`` values. No network calls, no date math.

Rules:

* A blank target means "no change": the current level is the target.
* A target below the current level is ignored, with a warning.
* "Ascended at cap" counts one more ascension (DESIGN.md section 6.1). The
  calculator only takes a level, so the request starts one level higher
  (80 becomes 81). That skips the ascension, but it also leaves out the EXP
  for that one level, so the EXP books come out slightly low.
* Talents with an unknown current level are skipped, with a warning.
"""

from __future__ import annotations

from dataclasses import dataclass

from gplanner.models import (
    ASCENSION_CAPS,
    TALENT_SLOTS,
    BuildTarget,
    CostRequest,
    TalentStep,
)

MAX_TALENT = 10


@dataclass(frozen=True)
class RequestPlan:
    request: CostRequest
    warnings: tuple[str, ...] = ()


def cost_request(target: BuildTarget) -> RequestPlan:
    warnings: list[str] = []
    level = target.level
    if target.ascended_at_cap and level in ASCENSION_CAPS:
        level += 1

    level_target = level
    if target.target_level is not None:
        if target.target_level < target.level:
            warnings.append(
                f"{target.name}: Target level {target.target_level} is below level "
                f"{target.level}. Ignored."
            )
        else:
            level_target = max(target.target_level, level)

    steps: list[TalentStep] = []
    for slot in TALENT_SLOTS:
        wanted = getattr(target.target_talents, slot)
        if wanted is None:
            continue
        label = f"Target {slot.title()}"
        if not 1 <= wanted <= MAX_TALENT:
            warnings.append(f"{target.name}: {label} {wanted} is outside 1-10. Ignored.")
            continue
        if target.talents is None:
            warnings.append(
                f"{target.name}: current talent levels are unknown, so {label} is skipped. "
                "Run sync-roster first."
            )
            continue
        current = getattr(target.talents, slot)
        if wanted < current:
            warnings.append(f"{target.name}: {label} {wanted} is below {current}. Ignored.")
        elif wanted > current:
            steps.append(TalentStep(slot=slot, current=current, target=wanted))

    request = CostRequest(
        hoyo_id=target.hoyo_id,
        element=target.element,
        level_current=level,
        level_target=level_target,
        talents=tuple(steps),
    )
    return RequestPlan(request, tuple(warnings))
