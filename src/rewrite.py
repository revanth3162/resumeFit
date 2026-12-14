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


class NormalizedContext(BaseModel):
    normalized: str = ""
    technologies: list[str] = Field(default_factory=list)
    metrics: list[str] = Field(default_factory=list)
    outcomes: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)


class NormalizedContextItem(BaseModel):
    id: str
    normalized: str = ""
    technologies: list[str] = Field(default_factory=list)
    metrics: list[str] = Field(default_factory=list)
    outcomes: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)


class NormalizedContextBatch(BaseModel):
    items: list[NormalizedContextItem] = Field(default_factory=list)


class RewrittenBullet(BaseModel):
    id: str
    original: str
    rewritten: str
    changed: bool
    wording_used: list[str]
    emphasized: list[str]
    note: str


SYSTEM = (
    "You rewrite resume bullets for a specific job. Synthesize the original bullet and its "
    "user-confirmed context into one concise, relevant bullet. Rewrite each supplied bullet "
    "independently and return one item per supplied id, preserving each id exactly. You may "
    "use only facts from that bullet or its supplied user-confirmed context. Preserve every "
    "number and every technology-like term in the original; add a number, technology, tool, employer, team size, or outcome "
    "only when it appears in the supplied user-confirmed context. For 'terms you may use' "
    "you may adopt that exact wording where natural; for 'topics to lead with' use only words "
    "already in the original and put that part first. Start with a strong past-tense verb; "
    "no first person. Improve grammar, clarity, and technical precision where the facts support it. "
    "The stated line limit is a hard requirement. If needed, remove redundant or lower-priority "
    "narrative and optional context to meet it; do not exceed the limit just to include every "
    "context detail. Keep required original terms and numbers, using compact slash-separated "
    "lists or parentheses where natural. Do not invent facts or contradict the original. "
    "Avoid merely cosmetic edits. Put each rewritten bullet in its item's 'text' field. "
    "If no meaningful improvement is possible, return that bullet unchanged."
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
    *,
    allowed_numbers: set[str] | None = None,
    max_lines: int | None = None,
) -> list[str]:
    issues = []
    allowed_numbers = allowed_numbers or set()
    vocab = set()
    for text in [original.text, *original.skills, *allowed]:
        vocab |= {_norm(token) for token in _tokens(text)}

    for i, token in enumerate(_tokens(new)):
        if _tech_like(token, i == 0) and _norm(token) not in vocab:
            issues.append(f"new term '{token}'")

    new_nums, old_nums = set(NUM.findall(new)), set(NUM.findall(original.text))
    for number in sorted(new_nums - old_nums - allowed_numbers):
        issues.append(f"new number '{number}'")
    for number in sorted(old_nums - new_nums):
        issues.append(f"dropped number '{number}'")

    kept = {_norm(token) for token in _tokens(new)}
    for i, token in enumerate(_tokens(original.text)):
        if _tech_like(token, i == 0) and _norm(token) not in kept:
            issues.append(f"dropped '{token}' from the original")

    if max_lines is None:
        if bullet_lines(new, chars_per_line) > bullet_lines(
            original.text, chars_per_line
        ):
            issues.append("longer than the original")
    elif bullet_lines(new, chars_per_line) > max_lines:
        issues.append(f"longer than {max_lines} lines")
    return issues


def _batch_prompt(
    jd_title: str,
    candidates: list[tuple[Bullet, list[str], list[str], list[str]]],
    confirmed: tuple[str, ...],
    line_budgets: dict[str, int],
    chars_per_line: int,
    rejected: dict[str, str] | None = None,
) -> str:
    sections = []
    for bullet, strong, partial, context in candidates:
        context_lines = "\n".join(f"  - {item}" for item in context) or "  - none"
        required_terms = list(
            dict.fromkeys(
                token
                for index, token in enumerate(_tokens(bullet.text))
                if _tech_like(token, index == 0)
            )
        )
        required_numbers = list(dict.fromkeys(NUM.findall(bullet.text)))
        usable_chars = max(1, int(chars_per_line * 0.95))
        section = (
            f"[{bullet.id}]\n"
            f"Original bullet: {bullet.text}\n"
            f"Line limit: {line_budgets[bullet.id]} lines.\n"
            f"Approximate character limit: "
            f"{line_budgets[bullet.id] * usable_chars} characters.\n"
            f"Original terms to preserve: {', '.join(required_terms) or 'none'}\n"
            f"Original numbers to preserve: {', '.join(required_numbers) or 'none'}\n"
            f"Terms you may use: {', '.join(strong + list(confirmed)) or 'none'}\n"
            f"Topics to lead with: {', '.join(partial) or 'none'}\n"
            f"User-confirmed context:\n{context_lines}"
        )
        if rejected and bullet.id in rejected:
            section += (
                f"\nYour previous rewrite failed checks: {rejected[bullet.id]}. "
                "Rewrite the whole bullet more concisely. The line limit is mandatory: "
                "remove optional context and compress narrative while preserving the "
                "listed original terms and numbers."
            )
        sections.append(section)
    return (
        f"Role being applied for: {jd_title}\n"
        "Rewrite the following bullets independently:\n\n"
        + "\n\n".join(sections)
    )


def normalize_context_batch(
    bank: BulletBank,
    extra_context: dict[str, str],
) -> dict[str, NormalizedContext]:
    """Turn rough user context into factual, canonical evidence text."""
    if not extra_context:
        return {}

    by_id = {bullet.id: bullet for bullet in bank.bullets}
    blocks = []
    for bullet_id, rough_context in extra_context.items():
        bullet = by_id.get(bullet_id)
        if bullet is None:
            continue
        known_terms = list(
            dict.fromkeys(
                [*bullet.skills, *bank.skills_inventory]
            )
        )
        blocks.append(
            f"[{bullet_id}]"
            f"\nOriginal bullet: {bullet.text}"
            f"\nKnown resume terms: {', '.join(known_terms) or 'none'}"
            f"\nUser's rough context: {rough_context}"
        )

    if not blocks:
        return {}

    prompt = (
        "Normalize the user context for each resume bullet.\n"
        "Preserve every explicitly stated fact. Correct grammar and spelling. "
        "Canonicalize technology names only when the name is clear from the context "
        "or present in the known resume terms. Do not expand guesses into facts.\n"
        "For each item return:\n"
        "- normalized: concise factual context, in complete sentences\n"
        "- technologies: exact technology names supported by the text\n"
        "- metrics: numbers or quantities explicitly stated\n"
        "- outcomes: measurable or explicit outcomes\n"
        "- uncertainties: claims that need user confirmation\n\n"
        + "\n\n".join(blocks)
    )
    try:
        output = generate_structured(
            prompt,
            (
                "You extract and clean evidence for a resume. Never invent facts, "
                "technology names, metrics, employers, teams, or outcomes. "
                "If a term is unclear, put it in uncertainties and do not promote "
                "it into technologies or normalized context."
            ),
            NormalizedContextBatch,
            seed=1,
        )
    except Exception as error:
        print(
            f"  context normalization unavailable "
            f"({type(error).__name__}); using the user's wording."
        )
        return {
            bullet_id: NormalizedContext(normalized=rough_context)
            for bullet_id, rough_context in extra_context.items()
        }

    normalized = {}
    for item in output.items:
        normalized[item.id] = NormalizedContext(
            normalized=item.normalized,
            technologies=item.technologies,
            metrics=item.metrics,
            outcomes=item.outcomes,
            uncertainties=item.uncertainties,
        )
    for bullet_id, rough_context in extra_context.items():
        normalized.setdefault(
            bullet_id,
            NormalizedContext(normalized=rough_context),
        )
    return normalized


def _evaluate_batch(
    candidates: list[tuple[Bullet, list[str], list[str], list[str]]],
    output: RewriteBatchOut,
    confirmed: tuple[str, ...],
    chars_per_line: int,
    line_budgets: dict[str, int],
) -> tuple[dict[str, RewrittenBullet], dict[str, str]]:
    returned: dict[str, list[str]] = {}
    for item in output.items:
        returned.setdefault(item.id, []).append(item.text)

    completed: dict[str, RewrittenBullet] = {}
    rejected: dict[str, str] = {}
    for bullet, strong, partial, context in candidates:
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
            strong + list(confirmed) + context,
            chars_per_line,
            allowed_numbers={
                number for item in context for number in NUM.findall(item)
            },
            max_lines=line_budgets[bullet.id],
        )
        if issues:
            rejected[bullet.id] = "; ".join(issues)
            continue

        changed = _norm(rewritten) != _norm(bullet.text) and rewritten != bullet.text
        if not changed and context:
            rejected[bullet.id] = (
                "returned unchanged despite supplied context"
            )
            continue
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
    max_lines_per_bullet: int = 3,
    extra_context: dict[str, str] | None = None,
    rewrite_all_selected: bool = False,
) -> list[RewrittenBullet]:
    by_id = {bullet.id: bullet for bullet in bank.bullets}
    normalized_context = normalize_context_batch(bank, extra_context or {})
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
        context = list(
            dict.fromkeys(
                [
                    *(
                        f"{confirmation.skill}: {confirmation.detail.strip()}"
                        for confirmation in bullet.confirmations
                        if confirmation.detail.strip()
                    ),
                    *(
                        note.strip()
                        for note in bullet.context_notes
                        if note.strip()
                    ),
                    *(
                        [
                            normalized_context[bullet.id].normalized.strip()
                            or extra_context[bullet.id].strip()
                        ]
                        if extra_context
                        and extra_context.get(bullet.id, "").strip()
                        else []
                    ),
                ]
            )
        )
        has_user_edit = any(
            variant.origin == "user_edit" for variant in bullet.variants
        )
        if rewrite_all_selected or partial or context or has_user_edit:
            candidates.append((bullet, strong, partial, context))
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

    rewrite_ids = [chosen.id for chosen in sel.chosen]
    if rewrite_all_selected:
        for bullet_id in sel.fixed_ids:
            bullet = by_id.get(bullet_id)
            if bullet is None or bullet.section not in {"project", "publication"}:
                continue
            if bullet_id in rewrite_ids:
                continue
            context = [
                note.strip()
                for note in bullet.context_notes
                if note.strip()
            ]
            candidates.append((bullet, [], [], context))
            rewrite_ids.append(bullet_id)

    line_budgets = {
        bullet.id: (
            2
            if bullet.section in {"project", "publication"}
            else max_lines_per_bullet
        )
        for bullet, _, _, _ in candidates
    }

    completed = unchanged.copy()
    if candidates:
        prompt = _batch_prompt(
            jd.title, candidates, confirmed, line_budgets, chars_per_line
        )
        output = generate_structured(
            prompt,
            SYSTEM,
            RewriteBatchOut,
            seed=1,
        )
        batch_completed, rejected = _evaluate_batch(
            candidates,
            output,
            confirmed,
            chars_per_line,
            line_budgets,
        )
        completed.update(batch_completed)
        remaining = rejected
        for _attempt in range(2):
            if not remaining:
                break
            retry_candidates = [
                candidate
                for candidate in candidates
                if candidate[0].id in remaining
            ]
            retry_prompt = _batch_prompt(
                jd.title,
                retry_candidates,
                confirmed,
                line_budgets,
                chars_per_line,
                remaining,
            )
            retry_output = generate_structured(
                retry_prompt,
                SYSTEM,
                RewriteBatchOut,
                seed=1,
            )
            retry_completed, retry_rejected = _evaluate_batch(
                retry_candidates,
                retry_output,
                confirmed,
                chars_per_line,
                line_budgets,
            )
            completed.update(retry_completed)
            remaining = retry_rejected
        for bullet, _, _, _ in candidates:
            if bullet.id in remaining:
                completed[bullet.id] = RewrittenBullet(
                    id=bullet.id,
                    original=bullet.text,
                    rewritten=bullet.text,
                    changed=False,
                    wording_used=[],
                    emphasized=[],
                    note=(
                        "kept original, rewrite failed checks: "
                        + remaining[bullet.id]
                    ),
                )

    return [completed[bullet_id] for bullet_id in rewrite_ids if bullet_id in completed]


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
