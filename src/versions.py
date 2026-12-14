import re

from .models import Bullet, BulletBank, JobDescription
from .selection import bullet_lines


def has_term(term: str, text: str) -> bool:
    pat = r"(?<![a-z0-9])" + re.escape(term.strip().lower()) + r"(?![a-z0-9])"
    return bool(re.search(pat, text.lower()))


def _hits(text: str, jd: JobDescription) -> int:
    return 2 * sum(
        has_term(skill, text) for skill in jd.required_skills
    ) + sum(has_term(skill, text) for skill in jd.preferred_skills)


def best_text(b: Bullet, jd: JobDescription, cpl: int, max_lines: int) -> str:
    cands = [b.text] + [
        variant.text
        for variant in b.variants
        if bullet_lines(variant.text, cpl) <= max_lines
    ]
    return max(cands, key=lambda text: (_hits(text, jd), -len(text)))


def effective_bank(
    bank: BulletBank,
    jd: JobDescription,
    cpl: int = 100,
    max_lines: int = 3,
) -> BulletBank:
    """The bank as it should be read for this JD: each bullet in its best version."""
    return bank.model_copy(
        update={
            "bullets": [
                bullet.model_copy(
                    update={"text": best_text(bullet, jd, cpl, max_lines)}
                )
                for bullet in bank.bullets
            ]
        }
    )
