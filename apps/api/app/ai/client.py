"""The Claude client shared by every AI feature.

AI is optional: with no ANTHROPIC_API_KEY the app runs on the rules and OCR alone, and the AI
endpoints answer 503 with a message saying how to switch it on.
"""

from functools import lru_cache
from typing import TypeVar

import anthropic
from pydantic import BaseModel

from app.config import get_settings

# On a policy decline the API re-runs the request on a fallback model it picks, inside the same call.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
AI_OFF = "AI is not set up on this server (ANTHROPIC_API_KEY is empty)."

T = TypeVar("T", bound=BaseModel)


class AiError(Exception):
    """Claude could not give an answer (not set up, refused, or the API failed)."""


def ai_enabled() -> bool:
    return bool(get_settings().anthropic_api_key)


@lru_cache
def get_client() -> anthropic.AsyncAnthropic:
    return anthropic.AsyncAnthropic(api_key=get_settings().anthropic_api_key, max_retries=3)


def request_options() -> dict:
    """Model and fallback arguments every call sends."""
    return {"model": get_settings().ai_model, "betas": [FALLBACK_BETA], "fallbacks": "default"}


async def structured(system: str, content: list[dict] | str, schema: type[T], effort: str | None = None) -> T:
    """One request whose answer is validated against `schema`."""
    if not ai_enabled():
        raise AiError(AI_OFF)
    try:
        response = await get_client().beta.messages.parse(
            **request_options(),
            max_tokens=16000,
            system=system,
            messages=[{"role": "user", "content": content}],
            output_config={"effort": effort or get_settings().ai_effort},
            output_format=schema,
        )
    except anthropic.APIStatusError as exc:
        raise AiError(f"Claude API error {exc.status_code}: {exc.message}") from exc
    except anthropic.APIConnectionError as exc:
        raise AiError("Claude API could not be reached") from exc
    if response.stop_reason == "refusal":
        raise AiError("Claude declined this request")
    if response.stop_reason == "max_tokens" or response.parsed_output is None:
        raise AiError("Claude's answer was cut off")
    return response.parsed_output
