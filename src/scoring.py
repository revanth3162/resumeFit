"""Evidence-based matching between job requirements and experience bullets."""

from concurrent.futures import ThreadPoolExecutor
from typing import Literal

from pydantic import BaseModel, Field

from .llm import generate_structured
from .models import BulletBank, JobDescription


class RequirementMatch(BaseModel):
    requirement: str
    importance: Literal["required", "preferred"]
    coverage: Literal["strong", "partial", "none"]
    evidence_bullet_ids: list[str] = Field(default_factory=list)
    reasoning: str


class MatchAnalysis(BaseModel):
    matches: list[RequirementMatch]


class MatchResult(BaseModel):
    score: float = Field(ge=0, le=100)
    required_score: float
    preferred_score: float
    matches: list[RequirementMatch]
    missing: list[str]
    weak: list[str]


IMPORTANCE_WEIGHT = {"required": 2.0, "preferred": 1.0}
COVERAGE_VALUE = {"strong": 1.0, "partial": 0.5, "none": 0.0}

SYSTEM = (
    "You judge how well a candidate's experience bullets cover each job requirement. "
    "Return exactly one entry per requirement given, in the same words. "
    "Judge only from the bullets provided. Never assume skills the bullets do not show. "
    "User-confirmed context attached to a bullet is evidence for that bullet and may support its coverage. "
    "A skill that appears only in the skills section, with no bullet demonstrating it, is at most partial; cite the id 'skills' for it. "
    "strong requires a bullet or the skills section that explicitly names the technology or a direct synonym. "
    "Related or adjacent experience is partial, never strong. "
    "If unsure between two levels, choose the lower one. "
    "strong = clear direct evidence; partial = related or indirect evidence; "
    "none = no evidence. "
    "Cite the ids of the bullets that support your judgment. "
    "Keep reasoning under 15 words."
)


def _build_prompt(jd: JobDescription, bank: BulletBank) -> str:
    bullet_lines = []
    for bullet in bank.bullets:
        context = [
            f"{confirmation.skill}: {confirmation.detail.strip()}"
            for confirmation in bullet.confirmations
            if confirmation.detail.strip()
        ]
        context.extend(
            note.strip() for note in bullet.context_notes if note.strip()
        )
        context_text = (
            f" | user-confirmed context: {'; '.join(dict.fromkeys(context))}"
            if context
            else ""
        )
        bullet_lines.append(
            f"[{bullet.id}] {bullet.text} | skills: {', '.join(bullet.skills)} "
            f"| metrics: {', '.join(bullet.metrics)}{context_text}"
        )
    bullets = "\n".join(bullet_lines)
    requirements = "\n".join(
        f"- required: {skill}" for skill in jd.required_skills
    )
    preferred = "\n".join(
        f"- preferred: {skill}" for skill in jd.preferred_skills
    )
    inv = ", ".join(bank.skills_inventory)
    return f"Requirements:\n{requirements}\n{preferred}\n\nSkills section (self-declared, not demonstrated): {inv}\n\nCandidate bullets:\n{bullets}"


def _enforce_evidence(analysis: MatchAnalysis, bank: BulletBank) -> None:
    valid = {b.id for b in bank.bullets} | {"skills"}
    for match in analysis.matches:
        match.evidence_bullet_ids = [
            bullet_id
            for bullet_id in match.evidence_bullet_ids
            if bullet_id in valid
        ]
        if match.coverage != "none" and not match.evidence_bullet_ids:
            match.coverage = "none"


def compute_score(analysis: MatchAnalysis) -> MatchResult:
    def percentage(items: list[RequirementMatch]) -> float:
        total = sum(IMPORTANCE_WEIGHT[match.importance] for match in items)
        earned = sum(
            IMPORTANCE_WEIGHT[match.importance] * COVERAGE_VALUE[match.coverage]
            for match in items
        )
        return round(100 * earned / total, 1) if total else 0.0

    required = [
        match for match in analysis.matches if match.importance == "required"
    ]
    preferred = [
        match for match in analysis.matches if match.importance == "preferred"
    ]
    return MatchResult(
        score=percentage(analysis.matches),
        required_score=percentage(required),
        preferred_score=percentage(preferred),
        matches=analysis.matches,
        missing=[m.requirement for m in analysis.matches if m.coverage == "none"],
        weak=[m.requirement for m in analysis.matches if m.coverage == "partial"],
    )


RANK = {"none": 0, "partial": 1, "strong": 2}
INV = {value: key for key, value in RANK.items()}


def _merge(analyses: list[MatchAnalysis], jd: JobDescription) -> MatchAnalysis:
    items = [(skill, "required") for skill in jd.required_skills] + [
        (skill, "preferred") for skill in jd.preferred_skills
    ]
    by_run = [
        {match.requirement.strip().lower(): match for match in analysis.matches}
        for analysis in analyses
    ]
    merged = []

    for requirement, importance in items:
        key = requirement.strip().lower()
        found = [run[key] for run in by_run if key in run]
        ranks = sorted(RANK[match.coverage] for match in found) or [0]
        coverage = INV[ranks[(len(ranks) - 1) // 2]]
        source = next(
            (match for match in found if match.coverage == coverage),
            None,
        )
        merged.append(
            RequirementMatch(
                requirement=requirement,
                importance=importance,
                coverage=coverage,
                evidence_bullet_ids=source.evidence_bullet_ids if source else [],
                reasoning=source.reasoning if source else "No judgment returned",
            )
        )

    return MatchAnalysis(matches=merged)


def match(jd: JobDescription, bank: BulletBank, runs: int = 3) -> MatchResult:
    prompt = _build_prompt(jd, bank)

    def _one(i: int) -> MatchAnalysis | None:
        try:
            analysis = generate_structured(
                prompt,
                SYSTEM,
                MatchAnalysis,
                seed=i + 1,
            )
            _enforce_evidence(analysis, bank)
            return analysis
        except Exception as e:
            print(f"vote {i + 1} failed: {type(e).__name__}: {str(e)[:200]}")
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        analyses = [a for a in pool.map(_one, range(runs)) if a is not None]

    if not analyses:
        raise RuntimeError("All judging calls failed, try again in a minute.")

    return compute_score(_merge(analyses, jd))
