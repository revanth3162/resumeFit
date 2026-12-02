"""Select experience bullets that maximize resume coverage."""

from pydantic import BaseModel, Field

from .models import Bullet, BulletBank
from .scoring import COVERAGE_VALUE, IMPORTANCE_WEIGHT, MatchResult, RequirementMatch


class Layout(BaseModel):
    slots: dict[str, int] = Field(default_factory=lambda: {"experience": 6})
    max_chars: int = 240
    must_keep: list[str] = Field(default_factory=list)


class SelectedBullet(BaseModel):
    id: str
    section: str
    text: str
    covers: list[str]
    gain: float


class Selection(BaseModel):
    chosen: list[SelectedBullet]
    fixed_ids: list[str]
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
    fixed_ids = {
        bullet.id for bullet in live if bullet.section not in layout.slots
    }
    skipped = [
        bullet.id
        for bullet in live
        if bullet.section in layout.slots and len(bullet.text) > layout.max_chars
    ]
    pools = {
        section: [
            bullet
            for bullet in live
            if bullet.section == section and len(bullet.text) <= layout.max_chars
        ]
        for section in layout.slots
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
                covers=[match.requirement for match in bullet_matches],
                gain=round(gain(bullet), 2),
            )
        )
        covered.update(match.requirement for match in bullet_matches)
        pool.remove(bullet)

    for section, slot_count in layout.slots.items():
        pool = pools[section]
        picked = 0
        for bullet_id in layout.must_keep:
            bullet = next((item for item in pool if item.id == bullet_id), None)
            if bullet is not None and picked < slot_count:
                take(bullet, pool)
                picked += 1
        while pool and picked < slot_count:
            best = max(
                pool,
                key=lambda bullet: (
                    gain(bullet),
                    bool(bullet.metrics),
                    -len(bullet.text),
                ),
            )
            take(best, pool)
            picked += 1

    chosen_ids = {bullet.id for bullet in chosen} | fixed_ids

    def on_resume(match: RequirementMatch) -> bool:
        return "skills" in match.evidence_bullet_ids or bool(
            chosen_ids.intersection(match.evidence_bullet_ids)
        )

    total = sum(IMPORTANCE_WEIGHT[match.importance] for match in result.matches)
    got = sum(
        _value(match) for match in result.matches if on_resume(match)
    )
    return Selection(
        chosen=chosen,
        fixed_ids=sorted(fixed_ids),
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
