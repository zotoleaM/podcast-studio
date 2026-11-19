"""The only module that talks to Anthropic (docs/ARCHITECTURE.md): one request, a pydantic answer.

Every LLM step (clipper, copywriter, subtitle proofreading) asks for JSON of a known shape. The
request uses structured outputs, so the answer follows the schema; pydantic still validates it,
because a schema can't say everything (ranges, rules across fields). A bad answer gets one retry
with the reason added; after that, LlmError, and the step decides: a warning, never a guess.

The LLM only judges. It receives text, never files, and never touches times or frames.

Written against anthropic 2.5.0. `temperature` is never sent: current models reject sampling
parameters. On models that support it, a declined request falls back on the server
(`fallbacks: "default"`), so a refusal on one model doesn't stop the step.
"""

import os
from dataclasses import dataclass
from typing import Any, TypeVar

import anthropic
from pydantic import BaseModel, ValidationError

from studio.config import LlmConfig, StudioConfig

T = TypeVar("T", bound=BaseModel)

RETRIES = 1
NO_MODELS_ENV = "STUDIO_NO_MODELS"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Models that accept server-side fallbacks (Haiku has none; older models predate them).
FALLBACK_MODELS = {
    "claude-sonnet-5-5",
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-fable-5-1",
    "claude-fable-5-2",
}
PROBLEM_MAX_CHARS = 600  # how much of a validation error goes back to the model
MISSING_CREDENTIALS = "Could not resolve authentication method"


class LlmError(RuntimeError):
    """No usable answer. The message is short and in Romanian: it goes to the report."""


class LlmUnavailable(LlmError):
    """No key, a rejected key or no network: the step continues without the LLM."""


@dataclass
class LlmUsage:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


class Llm:
    """One model, from `[llm]` in the config. `client` is for tests; by default the SDK's own.

    The SDK finds the credentials (ANTHROPIC_API_KEY from .env, or an `ant auth login`
    profile) and retries 429, 5xx and network errors on its own.
    """

    def __init__(self, config: LlmConfig, client: Any | None = None) -> None:
        self.config = config
        self.client = client if client is not None else anthropic.Anthropic()
        self.usage = LlmUsage()

    @property
    def name(self) -> str:
        return self.config.model

    def ask(self, schema: type[T], *, system: str, prompt: str) -> T:
        """The answer to `prompt` as a validated `schema`, or LlmError."""
        problem: str | None = None
        for _ in range(RETRIES + 1):
            content = prompt
            if problem is not None:
                content = (
                    f"{prompt}\n\nRăspunsul tău anterior nu a fost valid: {problem}\n"
                    "Răspunde din nou, respectând exact schema."
                )
            try:
                response = self._request(schema, system, content)
            except ValidationError as exc:  # the SDK parses too, and may refuse first
                problem = _short(exc)
                continue
            self._count(response)
            self._stop_if_unusable(response)
            text = next((block.text for block in response.content if block.type == "text"), "")
            try:
                return schema.model_validate_json(text)
            except ValidationError as exc:
                problem = _short(exc)
        raise LlmError(f"Răspunsul LLM-ului nu e valid nici după reîncercare: {problem}")

    def _request(self, schema: type[BaseModel], system: str, content: str) -> Any:
        settings = self.config
        options: dict[str, Any] = {
            "model": settings.model,
            "max_tokens": settings.max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": content}],
            "output_format": schema,
        }
        if settings.effort is not None:
            options["output_config"] = {"effort": settings.effort}
        if settings.model in FALLBACK_MODELS:
            options["betas"] = [FALLBACK_BETA]
            options["fallbacks"] = "default"
        try:
            return self.client.beta.messages.parse(**options)
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as exc:
            raise LlmUnavailable("Cheia Anthropic nu e acceptată: verifică .env.") from exc
        except anthropic.APIConnectionError as exc:  # also timeouts, after the SDK's retries
            raise LlmUnavailable("Nu ajung la API-ul Anthropic: verifică rețeaua.") from exc
        except anthropic.RateLimitError as exc:
            raise LlmError("Prea multe cereri la Anthropic: reîncearcă mai târziu.") from exc
        except (anthropic.BadRequestError, anthropic.NotFoundError) as exc:
            raise LlmError(f"API-ul a respins cererea ({settings.model}): {exc.message}") from exc
        except anthropic.APIStatusError as exc:
            raise LlmError(f"API-ul Anthropic nu răspunde (eroare {exc.status_code}).") from exc
        except TypeError as exc:
            if MISSING_CREDENTIALS in str(exc):
                raise LlmUnavailable("Lipsește ANTHROPIC_API_KEY în .env.") from exc
            raise

    def _count(self, response: Any) -> None:
        self.usage.calls += 1
        usage = getattr(response, "usage", None)
        if usage is not None:
            self.usage.input_tokens += usage.input_tokens or 0
            self.usage.output_tokens += usage.output_tokens or 0

    def _stop_if_unusable(self, response: Any) -> None:
        """A refusal or a cut-off answer won't get better by asking the same thing again."""
        if response.stop_reason == "refusal":
            details = getattr(response, "stop_details", None)
            category = getattr(details, "category", None)
            raise LlmError(f"Modelul a refuzat cererea ({category or 'fără motiv dat'}).")
        if response.stop_reason == "max_tokens":
            raise LlmError(
                f"Răspunsul a fost tăiat: mărește llm.max_tokens (acum {self.config.max_tokens})."
            )


def load_llm(config: StudioConfig) -> tuple[Llm | None, str | None]:
    """The configured LLM, or None and why. Tests never reach the real API (STUDIO_NO_MODELS)."""
    if os.environ.get(NO_MODELS_ENV):
        return None, f"modelele sunt oprite ({NO_MODELS_ENV})"
    return Llm(config.llm), None


def _short(error: ValidationError) -> str:
    return str(error)[:PROBLEM_MAX_CHARS]
