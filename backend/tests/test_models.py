import json
import typing
from pathlib import Path

import pytest
from pydantic import ValidationError

from studio.models import (
    AgentId,
    ApprovalOption,
    ApprovalRequest,
    CaptionCard,
    CaptionsFile,
    CaptionWord,
    Event,
    EventType,
    Setup,
    SetupRefined,
    Sync,
)

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "docs" / "event.schema.json"
SCHEMA = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def make_event(**overrides: object) -> Event:
    fields = {
        "seq": 0,
        "job_id": "ep01",
        "agent": "manager",
        "type": "log",
        "message": "salut",
        "ts": "2026-11-05T03:40:00.123Z",
    }
    return Event(**(fields | overrides))


def test_agent_ids_match_the_schema() -> None:
    assert set(typing.get_args(AgentId)) == set(SCHEMA["$defs"]["agent"]["enum"])


def test_event_types_match_the_schema() -> None:
    assert set(typing.get_args(EventType)) == set(SCHEMA["properties"]["type"]["enum"])


def test_event_fields_match_the_schema() -> None:
    assert set(Event.model_fields) == set(SCHEMA["properties"])


@pytest.mark.parametrize(
    "bad",
    [
        {"agent": "scranton"},
        {"type": "unknown"},
        {"seq": -1},
        {"job_id": "../etc"},
        {"message": "x" * 121},
        {"progress": 1.5},
        {"extra_field": 1},
    ],
)
def test_event_rejects_what_the_schema_rejects(bad: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        make_event(**bad)


def test_setup_accepts_the_example_from_the_docs() -> None:
    setup = Setup.model_validate(
        {
            "audio_mode": "MIX",
            "video_mode": "DEDICATED",
            "label": "B",
            "reference_audio": "cam_wide",
            "sources": [
                {
                    "id": "cam_wide",
                    "kind": "camera",
                    "clips": ["C0001.MP4", "C0002.MP4"],
                    "fps": "30000/1001",
                    "width": 3840,
                    "height": 2160,
                    "has_audio": True,
                    "vfr": False,
                    "timecode": None,
                    "shows": ["host", "guest"],
                },
                {"id": "cam_a", "kind": "camera", "clips": ["cam_a.mp4"], "shows": ["guest"]},
            ],
            "speakers": [
                {"id": "host", "name": "Mihai", "mic": None},
                {"id": "guest", "name": "Invitat", "mic": None},
            ],
            "warnings": [{"code": "LOW_RES_WIDE_CROP", "message": "..."}],
            "capabilities": {
                "switching": True,
                "virtual_angles": False,
                "vision": True,
                "split_screen": True,
            },
        }
    )
    assert setup.sources[1].clips == ["cam_a.mp4"]
    assert setup.capabilities.vision is True


def test_empty_setup_claims_no_detected_mode_and_no_capabilities() -> None:
    setup = Setup()
    assert setup.audio_mode is None
    assert setup.video_mode is None
    assert setup.label is None
    assert not any(setup.capabilities.model_dump().values())


def test_setup_refined_overrides_only_the_modes_it_has() -> None:
    setup = Setup(audio_mode="MIX", video_mode="DEDICATED", label="B")
    refined = SetupRefined(video_mode="SINGLE", label="D").apply_to(setup)
    assert refined.audio_mode == "MIX"
    assert refined.video_mode == "SINGLE"
    assert refined.label == "D"


def test_sync_accepts_the_example_from_the_docs() -> None:
    sync = Sync.model_validate(
        {
            "method": "audio",
            "offsets": {"cam_a/cam_a.mp4": "1234/30000s"},
            "drift_frames": {"cam_a": 0},
        }
    )
    assert sync.offsets["cam_a/cam_a.mp4"] == "1234/30000s"


def test_sync_rejects_a_float_style_offset() -> None:
    with pytest.raises(ValidationError):
        Sync(method="audio", offsets={"cam_a/cam_a.mp4": "1.5"})


def test_approval_request_needs_at_least_one_option() -> None:
    with pytest.raises(ValidationError):
        ApprovalRequest(id="q", kind="setup", question="?", options=[])


def test_approval_option_confidence_is_between_0_and_1() -> None:
    with pytest.raises(ValidationError):
        ApprovalOption(value="a", label="A", confidence=1.5)


# --- captions.json ---


def spoken(text: str, start: str, end: str) -> dict:
    return {"text": text, "start": start, "end": end}


@pytest.mark.parametrize(
    "word",
    [spoken("a", "1s", "1s"), spoken("  ", "0s", "1s"), {"text": "a", "start": 0.5, "end": "1s"}],
)
def test_a_caption_word_needs_text_a_duration_and_rational_times(word: dict) -> None:
    with pytest.raises(ValidationError):
        CaptionWord.model_validate(word | {"line": 0})


def test_a_card_is_consistent_with_its_words() -> None:
    words = [spoken("a", "0s", "1s") | {"line": 0}, spoken("b", "1s", "2s") | {"line": 1}]
    card = CaptionCard.model_validate({"start": "0s", "end": "2s", "speaker": None, "words": words})
    assert card.lines == ["a", "b"]
    assert json.loads(card.model_dump_json())["end"] == "2s"
    with pytest.raises(ValidationError, match="first word"):
        CaptionCard.model_validate({"start": "0s", "end": "3s", "speaker": None, "words": words})
    skipping = [words[0], words[1] | {"line": 2}]
    with pytest.raises(ValidationError, match="Line numbers"):
        CaptionCard.model_validate({"start": "0s", "end": "2s", "speaker": None, "words": skipping})


def test_cards_may_not_overlap() -> None:
    def card(start: str, end: str) -> dict:
        word = spoken("a", start, end) | {"line": 0}
        return {"start": start, "end": end, "speaker": "host", "words": [word]}

    CaptionsFile.model_validate({"preset": "clean", "cards": [card("0s", "1s"), card("1s", "2s")]})
    with pytest.raises(ValidationError, match="overlap"):
        CaptionsFile.model_validate(
            {"preset": "clean", "cards": [card("0s", "3/2s"), card("1s", "2s")]}
        )
