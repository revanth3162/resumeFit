from pathlib import Path

from pydantic import BaseModel, Field


class EntryMeta(BaseModel):
    key: str
    title: str = ""
    subtitle: str = ""
    dates: str = ""


class Education(BaseModel):
    institution: str
    degree: str
    dates: str = ""
    detail: str = ""


class Profile(BaseModel):
    name: str
    location: str = ""
    email: str = ""
    phone: str = ""
    links: list[str] = Field(default_factory=list)
    summary: str = ""
    skill_groups: dict[str, list[str]] = Field(default_factory=dict)
    entries: list[EntryMeta] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)


def load_profile(path: str) -> Profile:
    return Profile.model_validate_json(Path(path).read_text(encoding="utf-8"))
