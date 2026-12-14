"""Pydantic schemas for resume matching."""

from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator


class JobDescription(BaseModel):
    title: str
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    fundamentals: list[str] = Field(default_factory=list)
    min_years_experience: Optional[int] = None
    responsibilities: list[str] = Field(default_factory=list)


class Confirmation(BaseModel):
    skill: str
    detail: str = ""
    added: str


class Variant(BaseModel):
    text: str = Field(min_length=10)
    origin: Literal["rewrite", "user_edit"]
    skill: str | None = None
    added: str


class Bullet(BaseModel):
    id: str
    section: Literal["experience", "project", "publication", "other"] = "experience"
    selectable: bool = True
    weight: float = 1.0
    company: str
    role: str
    project: str | None = None
    text: str = Field(min_length=10)
    skills: list[str] = Field(default_factory=list)
    metrics: list[str] = Field(default_factory=list)
    confirmations: list[Confirmation] = Field(default_factory=list)
    context_notes: list[str] = Field(default_factory=list)
    variants: list[Variant] = Field(default_factory=list)

    @field_validator("skills")
    @classmethod
    def clean_skills(cls, value: list[str]) -> list[str]:
        seen, cleaned = set(), []
        for skill in value:
            skill = skill.strip()
            if skill and skill.lower() not in seen:
                seen.add(skill.lower())
                cleaned.append(skill)
        return cleaned


class BulletBank(BaseModel):
    skills_inventory: list[str] = Field(default_factory=list)
    bullets: list[Bullet]

    @model_validator(mode="after")
    def ids_must_be_unique(self) -> "BulletBank":
        ids = [bullet.id for bullet in self.bullets]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate bullet ids found")
        return self
