"""llm.py with a fake client: the request it sends, validation, the retry, and every failure."""

from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest
from pydantic import BaseModel, Field, ValidationError

from studio.config import LlmConfig, StudioConfig
from studio.llm import FALLBACK_BETA, Llm, LlmError, LlmUnavailable, load_llm


class Pick(BaseModel):
    title: str
    score: int = Field(ge=0, le=10)


def reply(text: str, stop: str = "end_turn", tokens: tuple[int, int] = (100, 20)) -> Any:
    return SimpleNamespace(
        stop_reason=stop,
        stop_details=None,
        content=[
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text=text),
        ],
        usage=SimpleNamespace(input_tokens=tokens[0], output_tokens=tokens[1]),
    )


class FakeClient:
    """Answers in order; an exception in the list is raised instead."""

    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.requests: list[dict[str, Any]] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self.parse))

    def parse(self, **options: Any) -> Any:
        self.requests.append(options)
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


def llm(*answers: Any, **settings: Any) -> tuple[Llm, FakeClient]:
    client = FakeClient(*answers)
    return Llm(LlmConfig(**settings), client=client), client


GOOD = '{"title": "Bună ziua", "score": 7}'


def status_error(kind: type[anthropic.APIStatusError], code: int) -> anthropic.APIStatusError:
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return kind("refuzat", response=httpx2.Response(code, request=request), body=None)


# --- the request ---


def test_the_answer_comes_back_validated() -> None:
    model, _ = llm(reply(GOOD))
    assert model.ask(Pick, system="s", prompt="p") == Pick(title="Bună ziua", score=7)


def test_the_request_uses_the_configured_model_and_the_schema() -> None:
    model, client = llm(reply(GOOD), model="claude-sonnet-5-5", max_tokens=9000)
    model.ask(Pick, system="Ești editor.", prompt="Alege.")
    sent = client.requests[0]
    assert sent["model"] == "claude-sonnet-5-5"
    assert sent["max_tokens"] == 9000
    assert sent["system"] == "Ești editor."
    assert sent["messages"] == [{"role": "user", "content": "Alege."}]
    assert sent["output_format"] is Pick


def test_sampling_parameters_are_never_sent_even_if_configured() -> None:
    model, client = llm(reply(GOOD), temperature=0.4)
    model.ask(Pick, system="s", prompt="p")
    assert not {"temperature", "top_p", "top_k"} & set(client.requests[0])


def test_effort_is_sent_only_when_set() -> None:
    model, client = llm(reply(GOOD), reply(GOOD))
    model.ask(Pick, system="s", prompt="p")
    assert "output_config" not in client.requests[0]
    model.config = LlmConfig(effort="medium")
    model.ask(Pick, system="s", prompt="p")
    assert client.requests[1]["output_config"] == {"effort": "medium"}


def test_a_model_with_server_side_fallbacks_gets_them() -> None:
    model, client = llm(reply(GOOD), model="claude-sonnet-5-5")
    model.ask(Pick, system="s", prompt="p")
    assert client.requests[0]["betas"] == [FALLBACK_BETA]
    assert client.requests[0]["fallbacks"] == "default"


def test_a_model_without_fallbacks_is_not_sent_them() -> None:
    model, client = llm(reply(GOOD), model="claude-haiku-5-5")
    model.ask(Pick, system="s", prompt="p")
    assert "fallbacks" not in client.requests[0]
    assert "betas" not in client.requests[0]


def test_usage_adds_up_across_calls() -> None:
    model, _ = llm(reply("nu e json", tokens=(50, 5)), reply(GOOD, tokens=(60, 6)))
    model.ask(Pick, system="s", prompt="p")
    assert (model.usage.calls, model.usage.input_tokens, model.usage.output_tokens) == (2, 110, 11)


# --- the retry ---


def test_an_invalid_answer_is_retried_once_with_the_reason() -> None:
    model, client = llm(reply('{"title": "x", "score": 42}'), reply(GOOD))
    assert model.ask(Pick, system="s", prompt="Alege.").score == 7
    second = client.requests[1]["messages"][0]["content"]
    assert second.startswith("Alege.")
    assert "nu a fost valid" in second
    assert "score" in second  # the reason names the field


def test_two_invalid_answers_are_an_error_not_a_guess() -> None:
    model, client = llm(reply("{}"), reply("tot nu"))
    with pytest.raises(LlmError, match="nici după reîncercare"):
        model.ask(Pick, system="s", prompt="p")
    assert len(client.requests) == 2


def test_a_validation_error_raised_by_the_sdk_counts_as_an_invalid_answer() -> None:
    with pytest.raises(ValidationError) as caught:  # a real one, as the SDK would raise it
        Pick.model_validate({"title": "x", "score": -1})
    model, client = llm(caught.value, reply(GOOD))
    assert model.ask(Pick, system="s", prompt="p").title == "Bună ziua"
    assert len(client.requests) == 2


# --- answers that a retry can't fix ---


def test_a_refusal_is_not_retried() -> None:
    refusal = reply("", stop="refusal")
    refusal.stop_details = SimpleNamespace(category="cyber")
    model, client = llm(refusal, reply(GOOD))
    with pytest.raises(LlmError, match="refuzat.*cyber"):
        model.ask(Pick, system="s", prompt="p")
    assert len(client.requests) == 1


def test_a_cut_off_answer_says_which_setting_to_raise() -> None:
    model, _ = llm(reply('{"title": "Bu', stop="max_tokens"), max_tokens=500)
    with pytest.raises(LlmError, match=r"llm\.max_tokens \(acum 500\)"):
        model.ask(Pick, system="s", prompt="p")


# --- API errors ---


@pytest.mark.parametrize(
    ("kind", "code"),
    [(anthropic.AuthenticationError, 401), (anthropic.PermissionDeniedError, 403)],
)
def test_a_rejected_key_means_unavailable(kind: type[anthropic.APIStatusError], code: int) -> None:
    model, _ = llm(status_error(kind, code))
    with pytest.raises(LlmUnavailable, match=".env"):
        model.ask(Pick, system="s", prompt="p")


def test_no_network_means_unavailable() -> None:
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    model, _ = llm(anthropic.APIConnectionError(request=request))
    with pytest.raises(LlmUnavailable, match="rețeaua"):
        model.ask(Pick, system="s", prompt="p")


def test_missing_credentials_mean_unavailable() -> None:
    model, _ = llm(TypeError('"Could not resolve authentication method. Expected one of ..."'))
    with pytest.raises(LlmUnavailable, match="ANTHROPIC_API_KEY"):
        model.ask(Pick, system="s", prompt="p")


def test_another_type_error_is_a_bug_and_stays_one() -> None:
    model, _ = llm(TypeError("something else"))
    with pytest.raises(TypeError):
        model.ask(Pick, system="s", prompt="p")


@pytest.mark.parametrize(
    ("kind", "code", "expected"),
    [
        (anthropic.BadRequestError, 400, "a respins"),
        (anthropic.NotFoundError, 404, "a respins"),
        (anthropic.RateLimitError, 429, "Prea multe cereri"),
        (anthropic.InternalServerError, 500, "eroare 500"),
    ],
)
def test_api_errors_become_short_messages(
    kind: type[anthropic.APIStatusError], code: int, expected: str
) -> None:
    model, _ = llm(status_error(kind, code))
    with pytest.raises(LlmError, match=expected) as caught:
        model.ask(Pick, system="s", prompt="p")
    assert not isinstance(caught.value, LlmUnavailable)


# --- loading ---


def test_tests_never_reach_the_real_api() -> None:
    found, reason = load_llm(StudioConfig())
    assert found is None
    assert reason is not None and "STUDIO_NO_MODELS" in reason


def test_outside_tests_the_configured_model_is_loaded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("STUDIO_NO_MODELS")
    config = StudioConfig()
    config.llm.model = "claude-haiku-5-5"
    found, reason = load_llm(config)
    assert reason is None
    assert found is not None and found.name == "claude-haiku-5-5"
