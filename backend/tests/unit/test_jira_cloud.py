import asyncio
import json
from datetime import UTC, datetime

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from app.config import Settings, load_settings
from app.integrations.jira_cloud import JiraCloud
from app.integrations.tickets import TicketError, adf, jira_mode


def configuration(**changes):
    return Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://skupulse@db/skupulse",
        jira_mode="live",
        jira_base_url="https://sandbox.atlassian.net",
        jira_email="operator@example.invalid",
        jira_api_token=SecretStr("test-token"),
        jira_project_key="OPS",
        jira_warning_priority_id="2",
        jira_critical_priority_id="1",
        **changes,
    )


def issue():
    return {
        "key": "OPS-7",
        "fields": {
            "project": {"key": "OPS"},
            "status": {"id": "10", "name": "Open"},
            "updated": "2026-12-06T08:00:00.000+0000",
            "labels": ["skupulse", "ska-" + 60 * "a"],
        },
    }


def test_live_contract_for_search_metadata_adf_comment_and_transition():
    async def run():
        requests = []

        def response(request):
            requests.append((request.method, request.url.path))
            assert request.url.host == "sandbox.atlassian.net"
            assert request.headers["authorization"].startswith("Basic ")
            path = request.url.path.removeprefix("/rest/api/3/")
            data = json.loads(request.content) if request.content else {}
            if path == "search/jql":
                assert 'project = "OPS" AND labels = "ska-' in data["jql"]
                return httpx.Response(200, json={"issues": []})
            if path.endswith("issuetypes"):
                return httpx.Response(200, json={"issueTypes": [{"name": "Task", "id": "100"}]})
            if path.endswith("issuetypes/100"):
                return httpx.Response(
                    200,
                    json={
                        "fields": [
                            {"fieldId": "summary", "required": True},
                            {"fieldId": "description"},
                            {"fieldId": "labels"},
                            {"fieldId": "priority", "allowedValues": [{"id": "1"}]},
                        ]
                    },
                )
            if path == "issue":
                assert data["fields"]["priority"] == {"id": "1"}
                assert data["fields"]["description"] == adf("Evidence")
                assert data["fields"]["labels"][0] == "skupulse"
                return httpx.Response(201, json={"key": "OPS-7"})
            if path.endswith("transitions"):
                if request.method == "POST":
                    assert data == {"transition": {"id": "81"}}
                    return httpx.Response(204)
                return httpx.Response(200, json={"transitions": [{"id": "81", "to": {"id": "20"}}]})
            if path.endswith("comment"):
                if request.method == "POST":
                    assert data["body"]["content"][-1] == adf("sku-marker")["content"][0]
                    return httpx.Response(201)
                return httpx.Response(
                    200, json={"comments": [{"body": adf("Body", "sku-marker")}], "total": 1}
                )
            return httpx.Response(200, json=issue())

        jira = JiraCloud(configuration(), transport=httpx.MockTransport(response))
        async with jira.client:
            assert await jira.find_by_correlation("ska-" + 60 * "a") is None
            ticket = await jira.create_ticket(
                "ska-" + 60 * "a", "Incident", adf("Evidence"), "CRITICAL"
            )
            assert ticket.url == "https://sandbox.atlassian.net/browse/OPS-7"
            assert ticket.updated_at == datetime(2026, 12, 6, 8, tzinfo=UTC)
            await jira.add_comment(ticket.key, "sku-marker", adf("Body"))
            assert await jira.find_comment(ticket.key, "sku-marker")
            assert await jira.get_transitions(ticket.key) == {"81": "20"}
            await jira.transition(ticket.key, "81")
            with pytest.raises(TicketError, match="PROJECT_MISMATCH"):
                await jira.get_ticket("OTHER-12")

    asyncio.run(run())


@pytest.mark.parametrize(
    ("response_code", "mutation", "expected", "retryable", "ambiguous"),
    [
        (401, False, "JIRA_UNAUTHORIZED", False, False),
        (403, False, "JIRA_FORBIDDEN", False, False),
        (429, True, "JIRA_RATE_LIMITED", True, False),
        (503, False, "JIRA_UPSTREAM", True, False),
        (503, True, "JIRA_UPSTREAM", False, True),
        (302, False, "JIRA_REQUEST_REJECTED", False, False),
    ],
)
def test_jira_http_failure_classification(response_code, mutation, expected, retryable, ambiguous):
    async def run():
        def response(request):
            assert request.url.host == "sandbox.atlassian.net"
            return httpx.Response(
                response_code,
                headers={
                    "Retry-After": "42",
                    "Location": "https://other.example.invalid/",
                },
            )

        jira = JiraCloud(configuration(), transport=httpx.MockTransport(response))
        async with jira.client:
            with pytest.raises(TicketError, match=expected) as caught:
                await jira.call("POST" if mutation else "GET", "issue", mutation=mutation)
            assert (caught.value.retryable, caught.value.ambiguous) == (retryable, ambiguous)
            if response_code == 429:
                assert caught.value.delay == 42

    asyncio.run(run())


def test_demo_forces_dry_run_and_live_requires_credentials():
    assert jira_mode(configuration()) == "dry_run"
    with pytest.raises(ValidationError, match="Live Jira requires"):
        Settings(
            _env_file=None,
            database_url="postgresql+asyncpg://skupulse@db/skupulse",
            jira_mode="live",
        )


def test_live_startup_error_names_missing_jira_configuration(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://skupulse@db/skupulse")
    monkeypatch.setenv("APP_MODE", "demo")
    monkeypatch.setenv("JIRA_MODE", "live")
    monkeypatch.delenv("JIRA_BASE_URL", raising=False)
    with pytest.raises(
        SystemExit, match="Live Jira requires an HTTPS URL, credentials and a project key"
    ):
        load_settings()
