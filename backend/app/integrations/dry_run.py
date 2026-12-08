from uuid import uuid4

from sqlalchemy import func, select

from app.domain.clock import SystemClock
from app.integrations.tickets import Ticket, TicketError
from app.models.jira import DryRunIssue
from app.repositories.catalog import lock_workspace


class DryRunTicketProvider:
    def __init__(self, sessions, workspace_id, clock=None):
        self.sessions = sessions
        self.workspace_id = workspace_id
        self.clock = clock or SystemClock()

    def query(self):
        return select(DryRunIssue).where(DryRunIssue.workspace_id == self.workspace_id)

    @staticmethod
    def ticket(issue):
        return Ticket(
            key=f"DEMO-{issue.number}",
            url=None,
            status_id=issue.status,
            status_name=issue.status.replace("_", " ").title(),
            updated_at=issue.observed_at,
            project="DEMO",
            labels=("skupulse", issue.correlation_id),
        )

    async def find_by_correlation(self, label):
        async with self.sessions() as db:
            row = await db.scalar(self.query().where(DryRunIssue.correlation_id == label))
            return self.ticket(row) if row else None

    async def create_ticket(self, label, summary, description, severity):
        async with self.sessions.begin() as db:
            await lock_workspace(db, self.workspace_id)
            row = await db.scalar(self.query().where(DryRunIssue.correlation_id == label))
            if row is None:
                number = await db.scalar(
                    select(func.coalesce(func.max(DryRunIssue.number), 0)).where(
                        DryRunIssue.workspace_id == self.workspace_id
                    )
                )
                row = DryRunIssue(
                    id=uuid4(),
                    workspace_id=self.workspace_id,
                    number=number + 1,
                    correlation_id=label,
                    status="open",
                    summary=summary,
                    description=description,
                    comments={},
                    observed_at=self.clock.now(),
                )
                db.add(row)
            return self.ticket(row)

    async def issue(self, db, key, *, lock=False):
        prefix, _, number = key.partition("-")
        if prefix != "DEMO" or not number.isascii() or not number.isdigit() or len(number) > 9:
            raise TicketError("JIRA_ISSUE_NOT_FOUND")
        query = self.query().where(DryRunIssue.number == int(number))
        row = await db.scalar(query.with_for_update() if lock else query)
        if row is None:
            raise TicketError("JIRA_ISSUE_NOT_FOUND")
        return row

    async def get_ticket(self, key):
        async with self.sessions() as db:
            return self.ticket(await self.issue(db, key))

    async def find_comment(self, key, marker):
        async with self.sessions() as db:
            return marker in (await self.issue(db, key)).comments

    async def add_comment(self, key, marker, body):
        async with self.sessions.begin() as db:
            row = await self.issue(db, key, lock=True)
            if marker not in row.comments:
                row.comments = {**row.comments, marker: body}
                row.observed_at = self.clock.now()

    async def get_transitions(self, key):
        await self.get_ticket(key)
        return {"done": "done", "open": "open", "in_progress": "in_progress"}

    async def transition(self, key, transition_id):
        if transition_id not in {"done", "open", "in_progress"}:
            raise TicketError("JIRA_INVALID_TRANSITION")
        async with self.sessions.begin() as db:
            row = await self.issue(db, key, lock=True)
            if row.status != transition_id:
                row.status = transition_id
                row.observed_at = self.clock.now()
