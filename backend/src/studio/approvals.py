"""Decisions that belong to me: asked in the terminal, or answered automatically when allowed.

The content of an approval goes to approvals.json, the chosen value to answers.json, and the
events carry only the approval id (docs/EVENTS.md).
"""

import sys
from collections.abc import Callable
from pathlib import Path

from studio.config import StudioConfig, load_answers
from studio.events import EventBus
from studio.fsutil import atomic_write_text, write_model
from studio.models import (
    AgentId,
    AnsweredBy,
    AnswersFile,
    ApprovalOption,
    ApprovalRecord,
    ApprovalRequest,
    ApprovalsFile,
)

NO_TERMINAL_MESSAGE = "Am nevoie de un răspuns, dar nu am terminal. Rulează cu --yes."


class ApprovalUnavailable(RuntimeError):
    """A decision is needed and nothing is allowed to make it."""


def load_approvals(work_dir: Path) -> ApprovalsFile:
    path = work_dir / "approvals.json"
    if not path.exists():
        return ApprovalsFile()
    return ApprovalsFile.model_validate_json(path.read_text(encoding="utf-8"))


class Approvals:
    def __init__(
        self,
        work_dir: Path,
        bus: EventBus,
        config: StudioConfig,
        *,
        yes: bool = False,
        input_fn: Callable[[str], str] = input,
        output_fn: Callable[[str], None] = print,
        is_tty: Callable[[], bool] = lambda: sys.stdin.isatty(),
    ) -> None:
        self.work_dir = work_dir
        self.bus = bus
        self.config = config
        self.yes = yes
        self.input_fn = input_fn
        self.output_fn = output_fn
        self.is_tty = is_tty

    def ask(self, agent: AgentId, request: ApprovalRequest) -> str:
        """Return the value of the chosen option. A question already answered isn't repeated."""
        saved = load_answers(self.work_dir).get(request.id)
        if saved in {option.value for option in request.options}:
            self.bus.emit(agent, "log", f"Folosesc răspunsul salvat: {request.question}")
            return saved

        answered_by = self._automatic_answerer(request)
        if answered_by is None and not self.is_tty():
            # Nothing changes on disk, but whoever reads the output still sees what is being asked.
            self._show(request)
            raise ApprovalUnavailable(NO_TERMINAL_MESSAGE)

        self._save_record(ApprovalRecord(request=request, agent=agent))
        self.bus.emit(agent, "approval_requested", request.question, approval_id=request.id)
        if answered_by is None:
            answer = self._prompt(request)
            answered_by = "terminal"
        else:
            answer = _best_option(request).value
        self._save_record(
            ApprovalRecord(
                request=request,
                agent=agent,
                status="resolved",
                answer=answer,
                answered_by=answered_by,
            )
        )
        self._save_answer(request.id, answer)
        label = next(o.label for o in request.options if o.value == answer)
        self.bus.emit(agent, "approval_resolved", f"Ales: {label}", approval_id=request.id)
        return answer

    def _automatic_answerer(self, request: ApprovalRequest) -> AnsweredBy | None:
        if self.yes:
            return "yes"
        if request.kind == "shorts":
            return None if self.config.shorts.require_approval else "config"
        return None if self.config.setup.ask_when_ambiguous else "config"

    def _show(self, request: ApprovalRequest) -> None:
        best = _best_option(request)
        self.output_fn(f"{request.question} [{request.id}]")
        for number, option in enumerate(request.options, start=1):
            suffix = " (implicit)" if option is best else ""
            self.output_fn(f"  {number}. {option.label}{suffix}")

    def _prompt(self, request: ApprovalRequest) -> str:
        best = _best_option(request)
        self._show(request)
        count = len(request.options)
        while True:
            try:
                raw = self.input_fn(f"Alege 1-{count} (Enter = implicit): ").strip()
            except EOFError:
                raise ApprovalUnavailable(NO_TERMINAL_MESSAGE) from None
            if not raw:
                return best.value
            if raw.isdecimal() and 1 <= int(raw) <= count:
                return request.options[int(raw) - 1].value
            self.output_fn("Alegere invalidă.")

    def _save_record(self, record: ApprovalRecord) -> None:
        records = load_approvals(self.work_dir).records
        ids = [existing.request.id for existing in records]
        if record.request.id in ids:
            records[ids.index(record.request.id)] = record
        else:
            records.append(record)
        write_model(self.work_dir / "approvals.json", ApprovalsFile(records=records))

    def _save_answer(self, approval_id: str, answer: str) -> None:
        answers = load_answers(self.work_dir) | {approval_id: answer}
        atomic_write_text(
            self.work_dir / "answers.json",
            AnswersFile(answers).model_dump_json(indent=2) + "\n",
        )


def _best_option(request: ApprovalRequest) -> ApprovalOption:
    """The highest-confidence option; on a tie, the first one."""
    return max(request.options, key=lambda option: option.confidence)
