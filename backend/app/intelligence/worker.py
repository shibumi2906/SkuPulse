import asyncio
import logging
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import select, update

from app.domain.clock import SystemClock
from app.incidents.service import append_event, state
from app.intelligence.contracts import Suggestion
from app.intelligence.grounding import InvalidSuggestion, MockProvider, render
from app.intelligence.providers import (
    HttpProvider,
    ProviderError,
    create_provider,
)
from app.logging import log_event
from app.models.incidents import Incident
from app.models.intelligence import AiAnalysis, AiDigest
from app.models.inventory import SyncRun
from app.repositories.catalog import lock_workspace

LOGGER = logging.getLogger(__name__)
SCHEMA = Suggestion.model_json_schema()


class IntelligenceWorker:
    def __init__(self, sessions, settings, workspace_id, *, clock=None, provider=None):
        self.sessions, self.settings, self.workspace_id = sessions, settings, workspace_id
        self.clock = clock or SystemClock()
        self.mock = MockProvider()
        self.provider_error = None
        try:
            self.provider = provider if provider is not None else create_provider(settings)
        except ProviderError as error:
            self.provider, self.provider_error = self.mock, error.code

    async def claim(self):
        now = self.clock.now()
        async with self.sessions.begin() as db:
            row = await db.scalar(
                select(AiAnalysis)
                .where(
                    AiAnalysis.workspace_id == self.workspace_id,
                    AiAnalysis.status == "PENDING",
                    (AiAnalysis.lease_until.is_(None) | (AiAnalysis.lease_until <= now)),
                )
                .order_by(AiAnalysis.created_at, AiAnalysis.id)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if row is None:
                return None
            row.lease_token = uuid4()
            row.lease_until = now + timedelta(seconds=2 * self.settings.llm_timeout_seconds + 30)
            return row

    async def reserve(self, row):
        async with self.sessions.begin() as db:
            current = await db.scalar(
                select(AiAnalysis)
                .where(
                    AiAnalysis.id == row.id,
                    AiAnalysis.workspace_id == self.workspace_id,
                    AiAnalysis.lease_token == row.lease_token,
                    AiAnalysis.lease_until > self.clock.now(),
                )
                .with_for_update()
            )
            if current is None or current.attempts >= 2:
                return False
            budget = await db.scalar(
                update(AiDigest)
                .where(
                    AiDigest.workspace_id == self.workspace_id,
                    AiDigest.run_id == row.run_id,
                    AiDigest.provider_calls < AiDigest.call_budget,
                )
                .values(provider_calls=AiDigest.provider_calls + 1)
                .returning(AiDigest.id)
            )
            if budget is None:
                return False
            current.attempts += 1
            return True

    async def generate(self, row):
        error = self.provider_error
        if row.requested_provider == "mock":
            output = render(
                row.evidence,
                await self.mock.generate("inventory", row.evidence, SCHEMA, str(row.id)),
            )
            return "READY", self.mock, output, None
        if self.provider.name != row.requested_provider or self.provider.model != row.model:
            error = error or "AI_PROVIDER_CHANGED"
        else:
            for _ in range(2):
                if not await self.reserve(row):
                    error = error or "AI_BUDGET_EXHAUSTED"
                    break
                try:
                    async with asyncio.timeout(self.settings.llm_timeout_seconds):
                        result = await self.provider.generate(
                            "inventory", row.evidence, SCHEMA, str(row.id)
                        )
                    return "READY", self.provider, render(row.evidence, result), None
                except ProviderError as exc:
                    error = exc.code
                    if not exc.retryable:
                        break
                except InvalidSuggestion as exc:
                    error = str(exc)
                except TimeoutError:
                    error = "AI_TIMEOUT"
        output = render(
            row.evidence, await self.mock.generate("inventory", row.evidence, SCHEMA, str(row.id))
        )
        return "FALLBACK", self.mock, output, error

    async def process_one(self):
        row = await self.claim()
        if row is None:
            return False
        try:
            status, provider, output, error = await self.generate(row)
        except (ValueError, KeyError, TypeError):
            status, provider, output, error = "FAILED", self.mock, None, "AI_EVIDENCE_INVALID"
        async with self.sessions.begin() as db:
            await lock_workspace(db, self.workspace_id)
            saved = await db.scalar(
                update(AiAnalysis)
                .where(
                    AiAnalysis.workspace_id == self.workspace_id,
                    AiAnalysis.id == row.id,
                    AiAnalysis.status == "PENDING",
                    AiAnalysis.lease_token == row.lease_token,
                    AiAnalysis.lease_until > self.clock.now(),
                )
                .values(
                    status=status,
                    provider=provider.name,
                    model=provider.model,
                    output=output.model_dump(mode="json") if output else None,
                    completed_at=self.clock.now(),
                    error=error,
                    lease_token=None,
                    lease_until=None,
                )
                .returning(AiAnalysis.id)
            )
            if saved and output:
                incident = await db.get(Incident, row.incident_id)
                run = await db.get(SyncRun, row.run_id)
                append_event(
                    db,
                    incident,
                    "AI_GENERATED",
                    state(incident),
                    run.as_of,
                    run_id=run.id,
                    actor="ai",
                    evidence={
                        "analysis_id": str(row.id),
                        "provider": provider.name,
                        "prompt_version": row.prompt_version,
                        "status": status,
                    },
                )
        return True

    async def run(self, stop):
        try:
            while not stop.is_set():
                try:
                    if await self.process_one():
                        continue
                except Exception as exc:
                    log_event(LOGGER, "ai_worker_failed", error_type=type(exc).__name__)
                try:
                    await asyncio.wait_for(stop.wait(), timeout=0.5)
                except TimeoutError:
                    pass
        finally:
            if isinstance(self.provider, HttpProvider):
                await self.provider.client.aclose()
