"""Reusable Gemini structured-output helpers."""

import hashlib
import json
import time
from pathlib import Path
from typing import TypeVar

import httpx
from google import genai
from google.genai import errors, types
from pydantic import BaseModel, ValidationError

from .config import settings
from .stats import bump


T = TypeVar("T", bound=BaseModel)

client = genai.Client(
    api_key=settings.gemini_api_key,
    http_options=types.HttpOptions(timeout=120_000),
)


def _call(prompt: str, config: types.GenerateContentConfig) -> str:
    models = tuple(dict.fromkeys((settings.llm_model, settings.fallback_model)))
    last_error: Exception | None = None

    for model_index, model in enumerate(models):
        for attempt in range(3):
            try:
                bump("calls")
                resp = client.models.generate_content(
                    model=model,
                    contents=prompt,
                    config=config,
                )
                if resp.text is None:
                    raise RuntimeError("Gemini response did not contain text.")
                return resp.text
            except (errors.ServerError, httpx.TimeoutException) as error:
                last_error = error
                wait = 2**attempt
                print(f"{model} busy, retrying in {wait}s...")
                bump("backoff_s", wait)
                time.sleep(wait)
            except errors.ClientError as e:
                if getattr(e, "code", None) != 429:
                    raise
                last_error = e
                wait = 5 * (attempt + 1)
                print(f"{model} rate limited, retrying in {wait}s...")
                bump("backoff_s", wait)
                time.sleep(wait)

        if model_index + 1 < len(models):
            print(f"{model} still unavailable, trying fallback...")

    raise RuntimeError(
        "Gemini is unavailable right now, try again later."
    ) from last_error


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
                settings.llm_model,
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

    config = types.GenerateContentConfig(
        system_instruction=system,
        response_mime_type="application/json",
        response_schema=schema,
        temperature=temperature,
        seed=seed,
    )

    for attempt in range(retries + 1):
        text = _call(prompt, config)
        try:
            output = schema.model_validate_json(text)
            if use_cache:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            return output
        except ValidationError as error:
            if attempt == retries:
                raise
            prompt += f"\n\nYour previous reply was invalid. Errors:\n{error}\nFix it."
