"""Reusable Claude structured-output helpers."""

import hashlib
import json
import time
from pathlib import Path
from typing import TypeVar

from anthropic import (
    APIConnectionError,
    APITimeoutError,
    Anthropic,
    InternalServerError,
    RateLimitError,
)
from pydantic import BaseModel, ValidationError

from .config import settings
from .stats import bump


T = TypeVar("T", bound=BaseModel)

client = Anthropic(
    api_key=settings.anthropic_api_key,
    timeout=120.0,
    max_retries=0,
)


def _call(
    prompt: str,
    system: str,
    schema: type[T],
    seed: int,
    temperature: float,
) -> str:
    models = tuple(
        dict.fromkeys((settings.claude_model, settings.claude_fallback_model))
    )
    last_error: Exception | None = None

    for model_index, model in enumerate(models):
        for attempt in range(3):
            try:
                bump("calls")
                run_system = system
                if seed:
                    run_system += (
                        f"\n\nThis is independent run {seed}. "
                        "Assess only this request."
                    )
                response = client.messages.parse(
                    model=model,
                    max_tokens=8192,
                    system=run_system,
                    messages=[{"role": "user", "content": prompt}],
                    output_format=schema,
                    extra_body={"temperature": temperature},
                )
                if response.parsed_output is None:
                    raise RuntimeError(
                        "Claude response did not contain structured output."
                    )
                return response.parsed_output.model_dump_json()
            except (
                InternalServerError,
                APIConnectionError,
                APITimeoutError,
            ) as error:
                last_error = error
                wait = 2**attempt
                print(f"{model} busy, retrying in {wait}s...")
                bump("backoff_s", wait)
                time.sleep(wait)
            except RateLimitError as error:
                last_error = error
                wait = 5 * (attempt + 1)
                print(f"{model} rate limited, retrying in {wait}s...")
                bump("backoff_s", wait)
                time.sleep(wait)

        if model_index + 1 < len(models):
            print(f"{model} still unavailable, trying Claude fallback...")

    raise RuntimeError("Claude is unavailable right now, try again later.") from last_error


def generate_structured(
    prompt: str,
    system: str,
    schema: type[T],
    retries: int = 1,
    seed: int = 0,
    temperature: float = 0.0,
    use_cache: bool = True,
) -> T:
    if retries < 0:
        raise ValueError("retries must be zero or greater")

    key = hashlib.sha256(
        json.dumps(
            [
                "anthropic",
                settings.claude_model,
                settings.claude_fallback_model,
                schema.__name__,
                system,
                prompt,
                seed,
                temperature,
            ]
        ).encode()
    ).hexdigest()[:24]
    path = Path("data/cache/llm") / f"{key}.json"
    if use_cache and path.exists():
        try:
            return schema.model_validate_json(path.read_text(encoding="utf-8"))
        except ValidationError:
            pass

    for attempt in range(retries + 1):
        try:
            text = _call(prompt, system, schema, seed, temperature)
            output = schema.model_validate_json(text)
            if use_cache:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            return output
        except ValidationError as error:
            if attempt == retries:
                raise
            prompt += f"\n\nYour previous reply was invalid. Errors:\n{error}\nFix it."
