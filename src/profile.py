import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator


_KNOWN = {
    "linkedin.com": "LinkedIn",
    "github.com": "GitHub",
    "gitlab.com": "GitLab",
    "leetcode.com": "LeetCode",
    "kaggle.com": "Kaggle",
    "medium.com": "Medium",
    "stackoverflow.com": "Stack Overflow",
    "x.com": "X",
    "twitter.com": "X",
}


def auto_label(url: str) -> str:
    host = (
        re.sub(r"^[a-z]+://", "", url.strip().lower())
        .split("/")[0]
        .removeprefix("www.")
    )
    for domain, name in _KNOWN.items():
        if host == domain or host.endswith("." + domain):
            return name
    return host


class Link(BaseModel):
    url: str
    label: str = ""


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
    links: list[Link] = Field(default_factory=list)
    link_style: Literal["label", "url"] = "label"
    summary: str = ""
    skill_groups: dict[str, list[str]] = Field(default_factory=dict)
    entries: list[EntryMeta] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)

    @field_validator("links", mode="before")
    @classmethod
    def _coerce_links(cls, value):
        out = []
        for item in value or []:
            if isinstance(item, str):
                item = {"url": item}
            if isinstance(item, dict):
                item = {**item}
                if not item.get("label"):
                    item["label"] = auto_label(item["url"])
            out.append(item)
        return out


def load_profile(path: str) -> Profile:
    return Profile.model_validate_json(Path(path).read_text(encoding="utf-8"))
