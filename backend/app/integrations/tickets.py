from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.config import Settings


@dataclass(frozen=True)
class Ticket:
    key: str
    url: str | None
    status_id: str
    status_name: str
    updated_at: datetime
    project: str
    labels: tuple[str, ...] = ()


class TicketError(Exception):
    def __init__(
        self, code: str, *, retryable: bool = False, ambiguous: bool = False, delay: float = 0
    ):
        super().__init__(code)
        self.code = code
        self.retryable = retryable
        self.ambiguous = ambiguous
        self.delay = delay


class TicketProvider(Protocol):
    async def find_by_correlation(self, label: str) -> Ticket | None: ...
    async def create_ticket(
        self, label: str, summary: str, description: dict, severity: str
    ) -> Ticket: ...
    async def get_ticket(self, key: str) -> Ticket: ...
    async def find_comment(self, key: str, marker: str) -> bool: ...
    async def add_comment(self, key: str, marker: str, body: dict) -> None: ...
    async def get_transitions(self, key: str) -> dict[str, str]: ...
    async def transition(self, key: str, transition_id: str) -> None: ...


class DisabledTicketProvider:
    async def unavailable(self, *_args):
        raise TicketError("JIRA_DISABLED")

    find_by_correlation = unavailable
    create_ticket = unavailable
    get_ticket = unavailable
    find_comment = unavailable
    add_comment = unavailable
    get_transitions = unavailable
    transition = unavailable


def jira_mode(settings: Settings) -> str:
    if settings.app_mode == "demo":
        return "dry_run"
    return settings.jira_mode


def writes_enabled(settings: Settings) -> bool:
    mode = jira_mode(settings)
    return mode == "dry_run" or (mode == "live" and settings.jira_live_writes)


def done_status(settings: Settings) -> str:
    return "done" if jira_mode(settings) == "dry_run" else settings.jira_done_status_id or ""


def adf(*paragraphs: str) -> dict:
    return {
        "type": "doc",
        "version": 1,
        "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": paragraph}]}
            for paragraph in paragraphs
            if paragraph
        ],
    }
