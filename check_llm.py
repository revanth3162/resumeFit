from pydantic import BaseModel

from src.config import settings
from src.llm import generate_structured


class Ping(BaseModel):
    ok: bool


print(
    "model:",
    settings.llm_model,
    "| fallback:",
    settings.fallback_model,
    "| offline:",
    getattr(settings, "offline", "n/a"),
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
