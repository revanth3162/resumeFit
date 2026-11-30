"""Job-description extraction."""

from .llm import generate_structured
from .models import JobDescription


SYSTEM = (
    "You extract structured data from job descriptions. "
    "Use short skill names (for example: Java, Kafka, System Design). "
    "Only include what the JD states."
)


def extract_jd(jd_text: str) -> JobDescription:
    return generate_structured(
        f"Job description:\n{jd_text}",
        SYSTEM,
        JobDescription,
    )
