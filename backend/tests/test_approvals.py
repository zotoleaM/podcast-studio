import json
from collections.abc import Callable, Iterable
from pathlib import Path

import pytest

from studio.approvals import Approvals, ApprovalUnavailable, load_approvals
from studio.config import StudioConfig, load_answers
from studio.events import EventBus, read_events
from studio.models import ApprovalKind, ApprovalOption, ApprovalRequest

Factory = Callable[..., Approvals]


def request(request_id: str = "q1", kind: ApprovalKind = "setup") -> ApprovalRequest:
    return ApprovalRequest(
        id=request_id,
        kind=kind,
        question="Camera 2 îl arată pe Mihai?",
        options=[
            ApprovalOption(value="no", label="Nu", confidence=0.2),
            ApprovalOption(value="yes", label="Da", confidence=0.8),
        ],
    )


def scripted_input(answers: Iterable[str]) -> Callable[[str], str]:
    remaining = iter(answers)

    def read(_prompt: str) -> str:
        try:
            return next(remaining)
        except StopIteration:
            raise EOFError from None

    return read


@pytest.fixture
def make_approvals(tmp_path: Path) -> Factory:
    def make(
        answers: Iterable[str] = (),
        *,
        yes: bool = False,
        tty: bool = True,
        config: StudioConfig | None = None,
    ) -> Approvals:
        return Approvals(
            tmp_path,
            EventBus.for_file("ep01", tmp_path / "events.jsonl"),
            config or StudioConfig(),
            yes=yes,
            input_fn=scripted_input(answers),
            output_fn=lambda _text: None,
            is_tty=lambda: tty,
        )

    return make


def event_types(tmp_path: Path) -> list[str]:
    return [event.type for event in read_events(tmp_path / "events.jsonl")]


def test_terminal_answer_is_the_chosen_option(make_approvals: Factory) -> None:
    assert make_approvals(["1"]).ask("reception", request()) == "no"


def test_enter_picks_the_highest_confidence_option(make_approvals: Factory) -> None:
    assert make_approvals([""]).ask("reception", request()) == "yes"


@pytest.mark.parametrize("bad", ["x", "0", "3", "-1", "1.5"])
def test_invalid_answer_asks_again(make_approvals: Factory, bad: str) -> None:
    assert make_approvals([bad, "1"]).ask("reception", request()) == "no"


def test_the_question_and_options_are_shown(tmp_path: Path) -> None:
    shown: list[str] = []
    approvals = Approvals(
        tmp_path,
        EventBus.for_file("ep01", tmp_path / "events.jsonl"),
        StudioConfig(),
        input_fn=scripted_input([""]),
        output_fn=shown.append,
        is_tty=lambda: True,
    )
    approvals.ask("reception", request())
    text = "\n".join(shown)
    assert "Camera 2 îl arată pe Mihai?" in text
    assert "Nu" in text
    assert "Da" in text


def test_yes_mode_picks_the_highest_confidence_without_asking(make_approvals: Factory) -> None:
    assert make_approvals(yes=True, tty=False).ask("reception", request()) == "yes"


def test_yes_mode_breaks_a_tie_with_the_first_option(make_approvals: Factory) -> None:
    tied = ApprovalRequest(
        id="tie",
        kind="setup",
        question="?",
        options=[ApprovalOption(value="a", label="A"), ApprovalOption(value="b", label="B")],
    )
    assert make_approvals(yes=True).ask("reception", tied) == "a"


def test_events_only_carry_the_approval_id(make_approvals: Factory, tmp_path: Path) -> None:
    make_approvals(yes=True).ask("reception", request())
    requested, resolved = read_events(tmp_path / "events.jsonl")
    assert (requested.type, requested.approval_id, requested.agent) == (
        "approval_requested",
        "q1",
        "reception",
    )
    assert (resolved.type, resolved.approval_id) == ("approval_resolved", "q1")
    line = (tmp_path / "events.jsonl").read_text(encoding="utf-8")
    assert '"options"' not in line


def test_the_resolution_names_only_the_chosen_label(
    make_approvals: Factory, tmp_path: Path
) -> None:
    make_approvals(yes=True).ask("reception", request())
    assert read_events(tmp_path / "events.jsonl")[-1].message == "Ales: Da"


def test_the_content_goes_to_approvals_json(make_approvals: Factory, tmp_path: Path) -> None:
    make_approvals(yes=True).ask("reception", request())
    record = load_approvals(tmp_path).records[0]
    assert record.request.options[1].value == "yes"
    assert (record.status, record.answer, record.answered_by) == ("resolved", "yes", "yes")
    assert record.agent == "reception"


def test_terminal_answer_is_recorded_as_terminal(make_approvals: Factory, tmp_path: Path) -> None:
    make_approvals(["1"]).ask("reception", request())
    assert load_approvals(tmp_path).records[0].answered_by == "terminal"


def test_answer_goes_to_answers_json(make_approvals: Factory, tmp_path: Path) -> None:
    make_approvals(["1"]).ask("reception", request())
    assert load_answers(tmp_path) == {"q1": "no"}


def test_a_question_is_pending_while_it_waits(tmp_path: Path) -> None:
    states: list[str] = []

    def read(_prompt: str) -> str:
        states.append(load_approvals(tmp_path).records[0].status)
        return ""

    approvals = Approvals(
        tmp_path,
        EventBus.for_file("ep01", tmp_path / "events.jsonl"),
        StudioConfig(),
        input_fn=read,
        output_fn=lambda _text: None,
        is_tty=lambda: True,
    )
    approvals.ask("reception", request())
    assert states == ["pending"]
    assert load_approvals(tmp_path).records[0].status == "resolved"


def test_an_answered_question_is_not_asked_again(make_approvals: Factory, tmp_path: Path) -> None:
    make_approvals(["1"]).ask("reception", request())
    types_before = event_types(tmp_path)
    assert make_approvals([]).ask("reception", request()) == "no"
    new_types = event_types(tmp_path)[len(types_before) :]
    assert new_types == ["log"]
    assert len(load_approvals(tmp_path).records) == 1


def test_a_saved_answer_no_longer_among_the_options_is_ignored(
    make_approvals: Factory, tmp_path: Path
) -> None:
    (tmp_path / "answers.json").write_text(json.dumps({"q1": "maybe"}), encoding="utf-8")
    assert make_approvals(["1"]).ask("reception", request()) == "no"
    assert load_answers(tmp_path) == {"q1": "no"}


def test_several_questions_are_all_kept(make_approvals: Factory, tmp_path: Path) -> None:
    approvals = make_approvals(yes=True)
    approvals.ask("reception", request("q1"))
    approvals.ask("vision", request("q2", kind="mapping"))
    assert [r.request.id for r in load_approvals(tmp_path).records] == ["q1", "q2"]
    assert set(load_answers(tmp_path)) == {"q1", "q2"}


def test_without_a_terminal_and_without_yes_it_refuses_and_changes_nothing(
    make_approvals: Factory, tmp_path: Path
) -> None:
    with pytest.raises(ApprovalUnavailable, match="--yes"):
        make_approvals(tty=False).ask("reception", request())
    assert event_types(tmp_path) == []
    assert load_approvals(tmp_path).records == []
    assert load_answers(tmp_path) == {}


def test_closed_input_refuses_and_saves_no_answer(make_approvals: Factory, tmp_path: Path) -> None:
    with pytest.raises(ApprovalUnavailable, match="--yes"):
        make_approvals([]).ask("reception", request())
    assert load_answers(tmp_path) == {}


@pytest.mark.parametrize(
    ("settings", "kind", "auto"),
    [
        ({"setup": {"ask_when_ambiguous": False}}, "setup", True),
        ({"setup": {"ask_when_ambiguous": False}}, "mapping", True),
        ({"setup": {"ask_when_ambiguous": False}}, "shorts", False),
        ({"shorts": {"require_approval": False}}, "shorts", True),
        ({"shorts": {"require_approval": False}}, "setup", False),
    ],
)
def test_config_can_decide_automatically_only_for_its_own_kind(
    make_approvals: Factory,
    tmp_path: Path,
    settings: dict,
    kind: ApprovalKind,
    auto: bool,
) -> None:
    config = StudioConfig.model_validate(settings)
    approvals = make_approvals(tty=False, config=config)
    if auto:
        assert approvals.ask("reception", request(kind=kind)) == "yes"
        assert load_approvals(tmp_path).records[0].answered_by == "config"
    else:
        with pytest.raises(ApprovalUnavailable):
            approvals.ask("reception", request(kind=kind))


def test_without_a_terminal_the_question_and_its_options_are_shown(tmp_path: Path) -> None:
    shown: list[str] = []
    approvals = Approvals(
        tmp_path,
        EventBus.for_file("ep01", tmp_path / "events.jsonl"),
        StudioConfig(),
        output_fn=shown.append,
        is_tty=lambda: False,
    )
    with pytest.raises(ApprovalUnavailable):
        approvals.ask("reception", request())
    assert "Camera 2 îl arată pe Mihai? [q1]" in shown
    assert "  2. Da (implicit)" in shown
