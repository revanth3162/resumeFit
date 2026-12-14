from pydantic import BaseModel

from src.config import settings
from src.llm import generate_structured


class Ping(BaseModel):
    ok: bool


print(
    "provider: Anthropic Claude | model:",
    settings.claude_model,
    "| fallback:",
    settings.claude_fallback_model,
)
try:
    print(
        generate_structured(
            "Reply with ok=true.",
            "You answer in JSON.",
            Ping,
            use_cache=False,
        )
    )
except Exception as error:
    print(type(error).__name__, str(error)[:600])
