"""Select bullets within resume section line budgets."""

import math

from pydantic import BaseModel, Field

from .models import Bullet, BulletBank
from .scoring import (
    COVERAGE_VALUE,
    IMPORTANCE_WEIGHT,
    MatchResult,
    RequirementMatch,
)


class Layout(BaseModel):
    # Sections listed here compete for space; other sections are shown as is.
    budgets: dict[str, int] = Field(default_factory=lambda: {"experience": 15})
    max_bullets: dict[str, int] = Field(default_factory=dict)
    chars_per_line: int = 100
    max_lines_per_bullet: int = 3
    must_keep: list[str] = Field(default_factory=list)


def bullet_lines(text: str, chars_per_line: int) -> int:
    usable = max(1, int(chars_per_line * 0.95))
    return max(1, math.ceil(len(text) / usable))


class SelectedBullet(BaseModel):
    id: str
    section: str
    text: str
    lines: int
    covers: list[str]
    gain: float


class Selection(BaseModel):
    chosen: list[SelectedBullet]
    fixed_ids: list[str]
    lines_used: dict[str, int]
    full_bank_score: float
    projected_score: float
    uncovered: list[str]
    weak: list[str]
    skipped_long: list[str]


def _value(match: RequirementMatch) -> float:
    return IMPORTANCE_WEIGHT[match.importance] * COVERAGE_VALUE[match.coverage]


def select_bullets(
    result: MatchResult,
    bank: BulletBank,
    layout: Layout | None = None,
) -> Selection:
    layout = layout or Layout()
    live = [bullet for bullet in bank.bullets if bullet.selectable]

    def line_count(bullet: Bullet) -> int:
        return bullet_lines(bullet.text, layout.chars_per_line)

    fixed_ids = {
        bullet.id for bullet in live if bullet.section not in layout.budgets
    }
    skipped = [
        bullet.id
        for bullet in live
        if bullet.section in layout.budgets
        and line_count(bullet) > layout.max_lines_per_bullet
    ]
    pools = {
        section: [
            bullet
            for bullet in live
            if bullet.section == section
            and line_count(bullet) <= layout.max_lines_per_bullet
        ]
        for section in layout.budgets
    }

    def covers(bullet: Bullet) -> list[RequirementMatch]:
        return [
            match
            for match in result.matches
            if bullet.id in match.evidence_bullet_ids
        ]

    covered = {
        match.requirement
        for match in result.matches
        if "skills" in match.evidence_bullet_ids
        or fixed_ids.intersection(match.evidence_bullet_ids)
    }
    chosen: list[SelectedBullet] = []

    def gain(bullet: Bullet) -> float:
        return sum(
            _value(match)
            for match in covers(bullet)
            if match.requirement not in covered
        )

    def take(bullet: Bullet, pool: list[Bullet]) -> None:
        bullet_matches = covers(bullet)
        chosen.append(
            SelectedBullet(
                id=bullet.id,
                section=bullet.section,
                text=bullet.text,
                lines=line_count(bullet),
                covers=[match.requirement for match in bullet_matches],
                gain=round(gain(bullet), 2),
            )
        )
        covered.update(match.requirement for match in bullet_matches)
        pool.remove(bullet)

    lines_used: dict[str, int] = {}
    for section, budget in layout.budgets.items():
        pool = pools[section]
        cap = layout.max_bullets.get(section, len(pool))
        used = count = 0
        for bullet_id in layout.must_keep:
            bullet = next((item for item in pool if item.id == bullet_id), None)
            if (
                bullet is not None
                and count < cap
                and used + line_count(bullet) <= budget
            ):
                take(bullet, pool)
                used += line_count(bullet)
                count += 1
        while pool and count < cap:
            fits = [
                bullet
                for bullet in pool
                if used + line_count(bullet) <= budget
            ]
            if not fits:
                break
            best = max(
                fits,
                key=lambda bullet: (
                    gain(bullet),
                    bool(bullet.metrics),
                    -line_count(bullet),
                ),
            )
            take(best, pool)
            used += line_count(best)
            count += 1
        lines_used[section] = used

    chosen_ids = {bullet.id for bullet in chosen} | fixed_ids

    def on_resume(match: RequirementMatch) -> bool:
        return "skills" in match.evidence_bullet_ids or bool(
            chosen_ids.intersection(match.evidence_bullet_ids)
        )

    total = sum(
        IMPORTANCE_WEIGHT[match.importance] for match in result.matches
    )
    got = sum(_value(match) for match in result.matches if on_resume(match))
    return Selection(
        chosen=chosen,
        fixed_ids=sorted(fixed_ids),
        lines_used=lines_used,
        full_bank_score=result.score,
        projected_score=round(100 * got / total, 1) if total else 0.0,
        uncovered=[
            match.requirement
            for match in result.matches
            if not on_resume(match)
        ],
        weak=[
            match.requirement
            for match in result.matches
            if on_resume(match) and match.coverage == "partial"
        ],
        skipped_long=skipped,
    )
