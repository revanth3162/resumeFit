from .models import BulletBank, JobDescription
from .rewrite import RewrittenBullet
from .scoring import match
from .selection import Selection


def resume_bank(
    sel: Selection,
    bank: BulletBank,
    rewrites: list[RewrittenBullet] | None = None,
) -> BulletBank:
    """What a recruiter or ATS would actually read: selected text only, no hidden tags."""
    new_text = {rewrite.id: rewrite.rewritten for rewrite in (rewrites or [])}
    keep = {chosen.id for chosen in sel.chosen} | set(sel.fixed_ids)
    bullets = [
        bullet.model_copy(
            update={
                "text": new_text.get(bullet.id, bullet.text),
                "skills": [],
                "metrics": [],
            }
        )
        for bullet in bank.bullets
        if bullet.id in keep
    ]
    return BulletBank(skills_inventory=bank.skills_inventory, bullets=bullets)


def before_after(
    jd: JobDescription,
    sel: Selection,
    bank: BulletBank,
    rewrites: list[RewrittenBullet],
):
    before = match(jd, resume_bank(sel, bank))
    after = match(jd, resume_bank(sel, bank, rewrites))
    return before, after
