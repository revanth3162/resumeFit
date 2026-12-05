"""Extract and validate structured resume bullets."""

import re
from typing import Literal

from pydantic import BaseModel, Field

from .llm import generate_structured
from .models import Bullet, BulletBank
from .parse import read_resume_text


class RawBullet(BaseModel):
    text: str
    skills: list[str] = Field(default_factory=list)
    metrics: list[str] = Field(default_factory=list)


class RawEntry(BaseModel):
    section: Literal["experience", "project", "publication", "other"]
    company: str
    role: str
    project: str | None = None
    bullets: list[RawBullet]


class RawResume(BaseModel):
    skills_inventory: list[str] = Field(default_factory=list)
    entries: list[RawEntry]


SYSTEM = (
    "You convert a resume into structured data. You copy; you never write. "
    "Rules: "
    "1) Bullet text must be copied word for word from the resume. Never paraphrase, "
    "shorten, merge or add. You may split one bullet into two only where it joins "
    "independent achievements at a natural boundary, each piece word for word. "
    "2) Skip contact details, summary, and education. "
    "3) section: experience for jobs and internships; project for personal or side "
    "projects; publication for papers; other for anything else with bullets. "
    "4) company: employer, project owner or publication venue. role: the title. "
    "project: the project or workstream name if the bullet clearly belongs to one. "
    "5) skills: technologies and skills the bullet text names, spelled as in the resume. "
    "6) metrics: numbers or quantities stated in the bullet, exactly as stated "
    "(for example '80% faster delivery'). Empty if none. "
    "7) skills_inventory: only items listed in the resume's skills section."
)


def redact(text: str) -> str:
    text = re.sub(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", "[email]", text)
    return re.sub(r"(?<!\w)\+?\d[\d\s().-]{8,}\d(?!\w)", "[phone]", text)


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def _has_term(term: str, source_lower: str) -> bool:
    pattern = r"(?<![a-z0-9])" + re.escape(term.strip().lower()) + r"(?![a-z0-9])"
    return bool(re.search(pattern, source_lower))


def build_bank(raw: RawResume, source: str) -> tuple[BulletBank, list[str]]:
    source_normalized = _norm(source)
    source_lower = " ".join(source.lower().split())
    report: list[str] = []
    bullets: list[Bullet] = []
    seen: set[str] = set()

    for entry in raw.entries:
        for raw_bullet in entry.bullets:
            key = _norm(raw_bullet.text)
            if len(raw_bullet.text.strip()) < 10 or key in seen:
                continue
            if key not in source_normalized:
                report.append(
                    f"REJECTED (not found in resume): {raw_bullet.text[:70]}"
                )
                continue
            seen.add(key)

            skills = []
            for skill in raw_bullet.skills:
                if _has_term(skill, source_lower):
                    skills.append(skill.strip())
                else:
                    report.append(f"dropped skill '{skill}' (not in resume text)")

            metrics = []
            for metric in raw_bullet.metrics:
                numbers = re.findall(r"\d+(?:[.,]\d+)?", metric)
                if numbers and all(number in raw_bullet.text for number in numbers):
                    metrics.append(metric)
                else:
                    report.append(
                        f"dropped metric '{metric}' (numbers not in bullet)"
                    )

            bullets.append(
                Bullet(
                    id=f"b{len(bullets) + 1:03d}",
                    section=entry.section,
                    company=entry.company,
                    role=entry.role,
                    project=entry.project,
                    text=raw_bullet.text.strip(),
                    skills=skills,
                    metrics=metrics,
                )
            )

    joined_bullets = "".join(_norm(bullet.text) for bullet in bullets)
    for chunk in re.split(r"\n\s*[–\-•●▪·*]\s+", "\n" + source)[1:]:
        head = _norm(chunk)[:60]
        if len(head) >= 20 and head not in joined_bullets:
            report.append(f"POSSIBLY MISSED: {chunk.strip()[:70]}")

    inventory = [
        skill.strip()
        for skill in raw.skills_inventory
        if _has_term(skill, source_lower)
    ]
    return BulletBank(skills_inventory=inventory, bullets=bullets), report


def ingest_resume(path: str) -> tuple[BulletBank, list[str]]:
    source = redact(read_resume_text(path))
    raw = generate_structured(f"Resume:\n{source}", SYSTEM, RawResume)
    return build_bank(raw, source)
