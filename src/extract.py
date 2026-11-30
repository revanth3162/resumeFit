import hashlib
from pathlib import Path

from .llm import generate_structured
from .models import JobDescription

CACHE = Path("data/cache")

SYSTEM = (
    "You extract structured data from job descriptions. "
    "Use short, canonical skill names (for example: Java, Kafka, System Design). "
    "List at most 10 required_skills and 8 preferred_skills; merge near-duplicates. "
    "Generic computer science topics (data structures, algorithms, object-oriented design, "
    "problem solving) go in fundamentals, not in the skills lists. "
    "Only include what the JD states."
)


def extract_jd(jd_text: str) -> JobDescription:
    CACHE.mkdir(parents=True, exist_ok=True)

    key = hashlib.sha256(jd_text.strip().encode()).hexdigest()[:16]
    path = CACHE / f"{key}.json"

    if path.exists():
        return JobDescription.model_validate_json(path.read_text(encoding="utf-8"))

    jd = generate_structured(f"Job description:\n{jd_text}", SYSTEM, JobDescription)
    path.write_text(jd.model_dump_json(indent=2), encoding="utf-8")
    return jd
