import re
from typing import Literal

from pydantic import BaseModel, Field

from .llm import generate_structured
from .models import Bullet, BulletBank, JobDescription
from .scoring import MatchResult
from .selection import Selection, bullet_lines


class RewriteItemOut(BaseModel):
    id: str
    text: str


class RewriteBatchOut(BaseModel):
    items: list[RewriteItemOut] = Field(default_factory=list)


class RewrittenBullet(BaseModel):
    id: str
    original: str
    rewritten: str
    changed: bool
    wording_used: list[str]
    emphasized: list[str]
    note: str


SYSTEM = (
    "You lightly edit resume bullets for a specific job. Rewrite each supplied bullet "
    "independently and return one item per supplied id, preserving each id exactly. You may "
    "only rephrase and reorder facts already in that bullet. Keep every number exactly as is; "
    "never add a technology, tool, employer, team size, number or outcome that is not in the "
    "original; for 'terms you may use' you may adopt that exact wording where natural; for "
    "'topics to lead with' use only words already in the original and put that part first; "
    "start with a strong past-tense verb; no first person; never make a bullet longer than "
    "its original. Put each rewritten bullet in its item's 'text' field. If no improvement "
    "is possible, return that bullet unchanged."
)

NUM = re.compile(r"\d+(?:[.,]\d+)?")
WORD = re.compile(r"[A-Za-z0-9.][A-Za-z0-9.+#]*")


def _tokens(text: str) -> list[str]:
    return WORD.findall(text)


def _norm(tok: str) -> str:
    return tok.lower().strip(".")


def _tech_like(tok: str, is_first: bool) -> bool:
    core = tok.strip(".")
    if not core or core.isdigit():
        return False  # numbers are checked separately
    if any(c.isdigit() or c in "+#" for c in core):
        return True
    if "." in core:
        return True
    if any(c.isupper() for c in core[1:]):
        return True
    return core[0].isupper() and not is_first


def check(
    original: Bullet,
    new: str,
    allowed: list[str],
    chars_per_line: int,
) -> list[str]:
    issues = []
    vocab = set()
    for text in [original.text, *original.skills, *allowed]:
        vocab |= {_norm(token) for token in _tokens(text)}

    for i, token in enumerate(_tokens(new)):
        if _tech_like(token, i == 0) and _norm(token) not in vocab:
            issues.append(f"new term '{token}'")

    new_nums, old_nums = set(NUM.findall(new)), set(NUM.findall(original.text))
    for number in sorted(new_nums - old_nums):
        issues.append(f"new number '{number}'")
    for number in sorted(old_nums - new_nums):
        issues.append(f"dropped number '{number}'")

    kept = {_norm(token) for token in _tokens(new)}
    for i, token in enumerate(_tokens(original.text)):
        if _tech_like(token, i == 0) and _norm(token) not in kept:
            issues.append(f"dropped '{token}' from the original")

    if bullet_lines(new, chars_per_line) > bullet_lines(
        original.text, chars_per_line
    ):
        issues.append("longer than the original")
    return issues


def _batch_prompt(
    jd_title: str,
    candidates: list[tuple[Bullet, list[str], list[str]]],
    confirmed: tuple[str, ...],
    rejected: dict[str, str] | None = None,
) -> str:
    sections = []
    for bullet, strong, partial in candidates:
        section = (
            f"[{bullet.id}]\n"
            f"Original bullet: {bullet.text}\n"
            f"Terms you may use: {', '.join(strong + list(confirmed)) or 'none'}\n"
            f"Topics to lead with: {', '.join(partial) or 'none'}"
        )
        if rejected and bullet.id in rejected:
            section += (
                f"\nYour previous rewrite was rejected: {rejected[bullet.id]}. "
                "Fix it while preserving the original facts."
            )
        sections.append(section)
    return (
        f"Role being applied for: {jd_title}\n"
        "Rewrite the following bullets independently:\n\n"
        + "\n\n".join(sections)
    )


def _evaluate_batch(
    candidates: list[tuple[Bullet, list[str], list[str]]],
    output: RewriteBatchOut,
    confirmed: tuple[str, ...],
    chars_per_line: int,
) -> tuple[dict[str, RewrittenBullet], dict[str, str]]:
    returned: dict[str, list[str]] = {}
    for item in output.items:
        returned.setdefault(item.id, []).append(item.text)

    completed: dict[str, RewrittenBullet] = {}
    rejected: dict[str, str] = {}
    for bullet, strong, partial in candidates:
        candidates_for_id = returned.get(bullet.id, [])
        if len(candidates_for_id) != 1:
            rejected[bullet.id] = (
                "missing from batch response"
                if not candidates_for_id
                else "duplicated in batch response"
            )
            continue

        rewritten = " ".join(candidates_for_id[0].split())
        issues = check(
            bullet,
            rewritten,
            strong + list(confirmed),
            chars_per_line,
        )
        if issues:
            rejected[bullet.id] = "; ".join(issues)
            continue

        changed = _norm(rewritten) != _norm(bullet.text) and rewritten != bullet.text
        completed[bullet.id] = RewrittenBullet(
            id=bullet.id,
            original=bullet.text,
            rewritten=rewritten if changed else bullet.text,
            changed=changed,
            wording_used=strong,
            emphasized=partial,
            note="ok" if changed else "model returned it unchanged",
        )
    return completed, rejected


def rewrite_selection(
    jd: JobDescription,
    result: MatchResult,
    sel: Selection,
    bank: BulletBank,
    confirmed: tuple[str, ...] = (),
    chars_per_line: int = 100,
) -> list[RewrittenBullet]:
    by_id = {bullet.id: bullet for bullet in bank.bullets}
    candidates = []
    unchanged = {}
    for chosen_bullet in sel.chosen:
        bullet = by_id[chosen_bullet.id]
        cited = [
            match
            for match in result.matches
            if bullet.id in match.evidence_bullet_ids
        ]
        strong = [
            match.requirement for match in cited if match.coverage == "strong"
        ]
        partial = [
            match.requirement for match in cited if match.coverage == "partial"
        ]
        if partial:
            candidates.append((bullet, strong, partial))
        else:
            unchanged[bullet.id] = RewrittenBullet(
                id=bullet.id,
                original=bullet.text,
                rewritten=bullet.text,
                changed=False,
                wording_used=[],
                emphasized=[],
                note="nothing to improve, unchanged",
            )

    completed = unchanged.copy()
    if candidates:
        prompt = _batch_prompt(jd.title, candidates, confirmed)
        output = generate_structured(
            prompt,
            SYSTEM,
            RewriteBatchOut,
            seed=1,
            temperature=0.2,
        )
        batch_completed, rejected = _evaluate_batch(
            candidates,
            output,
            confirmed,
            chars_per_line,
        )
        completed.update(batch_completed)
        if rejected:
            retry_candidates = [
                candidate
                for candidate in candidates
                if candidate[0].id in rejected
            ]
            retry_prompt = _batch_prompt(
                jd.title,
                retry_candidates,
                confirmed,
                rejected,
            )
            retry_output = generate_structured(
                retry_prompt,
                SYSTEM,
                RewriteBatchOut,
                seed=1,
                temperature=0.2,
            )
            retry_completed, retry_rejected = _evaluate_batch(
                retry_candidates,
                retry_output,
                confirmed,
                chars_per_line,
            )
            completed.update(retry_completed)
            for bullet, _, _ in retry_candidates:
                if bullet.id in retry_rejected:
                    completed[bullet.id] = RewrittenBullet(
                        id=bullet.id,
                        original=bullet.text,
                        rewritten=bullet.text,
                        changed=False,
                        wording_used=[],
                        emphasized=[],
                        note=(
                            "kept original, rewrite failed checks: "
                            + retry_rejected[bullet.id]
                        ),
                    )

    return [completed[chosen.id] for chosen in sel.chosen]


class GapAdvice(BaseModel):
    requirement: str
    action: Literal[
        "add_existing_experience",
        "learn_and_build",
        "interview_prep_only",
    ]
    suggestion: str


class GapAdviceList(BaseModel):
    items: list[GapAdvice] = Field(default_factory=list)


ADVICE_SYSTEM = (
    "You give honest advice on job requirements a candidate's resume does not show. "
    "Never write a resume bullet claiming the skill. For each requirement choose one action: "
    "add_existing_experience (the candidate may already have done this and should add a true "
    "bullet to their bank), learn_and_build (needs real learning plus a small project), or "
    "interview_prep_only (a general fundamental that resumes rarely prove). "
    "Keep each suggestion under 25 words."
)


def advise_gaps(
    jd: JobDescription,
    result: MatchResult,
    sel: Selection,
) -> tuple[list[GapAdvice], list[str]]:
    missing = [
        (match.requirement, match.importance)
        for match in result.matches
        if match.coverage == "none"
    ]
    left_out = [
        match.requirement
        for match in result.matches
        if match.coverage != "none" and match.requirement in sel.uncovered
    ]
    items: list[GapAdvice] = []
    if missing or jd.fundamentals:
        lines = [f"- {requirement} ({importance})" for requirement, importance in missing]
        lines += [f"- {fundamental} (fundamental)" for fundamental in jd.fundamentals]
        out = generate_structured(
            f"Role: {jd.title}\nRequirements not shown on the resume:\n"
            + "\n".join(lines),
            ADVICE_SYSTEM,
            GapAdviceList,
        )
        items = out.items
    return items, left_out
