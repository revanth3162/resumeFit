"""Evidence-based matching between job requirements and experience bullets."""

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
    gaps: list[str]


IMPORTANCE_WEIGHT = {"required": 2.0, "preferred": 1.0}
COVERAGE_VALUE = {"strong": 1.0, "partial": 0.5, "none": 0.0}

SYSTEM = (
    "You judge how well a candidate's experience bullets cover each job requirement. "
    "Return exactly one entry per requirement given, in the same words. "
    "Judge only from the bullets provided. Never assume skills the bullets do not show. "
    "strong = clear direct evidence; partial = related or indirect evidence; "
    "none = no evidence. "
    "Cite the ids of the bullets that support your judgment. "
    "Keep reasoning to one short sentence."
)


def _build_prompt(jd: JobDescription, bank: BulletBank) -> str:
    bullets = "\n".join(
        f"[{bullet.id}] {bullet.text} | skills: {', '.join(bullet.skills)} "
        f"| metrics: {', '.join(bullet.metrics)}"
        for bullet in bank.bullets
    )
    requirements = "\n".join(
        f"- required: {skill}" for skill in jd.required_skills
    )
    preferred = "\n".join(
        f"- preferred: {skill}" for skill in jd.preferred_skills
    )
    return (
        f"Requirements:\n{requirements}\n{preferred}"
        f"\n\nCandidate bullets:\n{bullets}"
    )


def _enforce_evidence(analysis: MatchAnalysis, bank: BulletBank) -> None:
    valid_ids = {bullet.id for bullet in bank.bullets}
    for match in analysis.matches:
        match.evidence_bullet_ids = [
            bullet_id
            for bullet_id in match.evidence_bullet_ids
            if bullet_id in valid_ids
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
        gaps=[
            match.requirement
            for match in analysis.matches
            if match.coverage != "strong"
        ],
    )


def match(jd: JobDescription, bank: BulletBank) -> MatchResult:
    analysis = generate_structured(
        _build_prompt(jd, bank),
        SYSTEM,
        MatchAnalysis,
    )
    _enforce_evidence(analysis, bank)
    return compute_score(analysis)
