import re
from datetime import datetime
from email.utils import parsedate_to_datetime

import httpx

from app.domain.clock import SystemClock, utc
from app.integrations.tickets import Ticket, TicketError, adf

ISSUE_KEY = re.compile(r"[A-Z][A-Z0-9]{1,29}-[0-9]{1,12}")
LABEL = re.compile(r"ska-[a-f0-9]{60}")


def retry_after(value):
    try:
        return max(0, int(value))
    except (ValueError, TypeError):
        try:
            return max(0, (parsedate_to_datetime(value) - SystemClock().now()).total_seconds())
        except (ValueError, TypeError, OverflowError):
            return 0


class JiraCloud:
    def __init__(self, settings, *, transport=None):
        self.origin = settings.jira_base_url.rstrip("/")
        self.project = settings.jira_project_key
        self.issue_type = settings.jira_issue_type
        self.priorities = {
            "WARNING": settings.jira_warning_priority_id,
            "CRITICAL": settings.jira_critical_priority_id,
        }
        self.client = httpx.AsyncClient(
            base_url=f"{self.origin}/rest/api/3/",
            auth=(settings.jira_email, settings.jira_api_token.get_secret_value()),
            headers={"Accept": "application/json"},
            timeout=10,
            follow_redirects=False,
            trust_env=False,
            transport=transport,
        )

    async def call(self, method, path, *, mutation=False, **kwargs):
        try:
            response = await self.client.request(method, path, **kwargs)
        except httpx.RequestError:
            raise TicketError(
                "JIRA_TRANSPORT", retryable=not mutation, ambiguous=mutation
            ) from None
        code = response.status_code
        if code == 429:
            raise TicketError(
                "JIRA_RATE_LIMITED",
                retryable=True,
                delay=retry_after(response.headers.get("Retry-After")),
            )
        if code >= 500:
            raise TicketError("JIRA_UPSTREAM", retryable=not mutation, ambiguous=mutation)
        if not 200 <= code < 300:
            error = {
                401: "JIRA_UNAUTHORIZED",
                403: "JIRA_FORBIDDEN",
                404: "JIRA_ISSUE_NOT_FOUND",
            }.get(code, "JIRA_REQUEST_REJECTED")
            raise TicketError(error)
        if not response.content:
            return {}
        try:
            return response.json()
        except ValueError:
            raise TicketError("JIRA_RESPONSE_INVALID", ambiguous=mutation) from None

    def issue_path(self, key):
        if not ISSUE_KEY.fullmatch(key) or key.rsplit("-", 1)[0] != self.project:
            raise TicketError("JIRA_PROJECT_MISMATCH")
        return f"issue/{key}"

    def parse_ticket(self, data):
        try:
            key = data["key"]
            self.issue_path(key)
            fields = data["fields"]
            project = fields["project"]["key"]
            if project != self.project:
                raise TicketError("JIRA_PROJECT_MISMATCH")
            return Ticket(
                key=key,
                url=f"{self.origin}/browse/{key}",
                status_id=str(fields["status"]["id"]),
                status_name=fields["status"]["name"],
                updated_at=utc(datetime.fromisoformat(fields["updated"])),
                project=project,
                labels=tuple(fields.get("labels", [])),
            )
        except (KeyError, TypeError, ValueError):
            raise TicketError("JIRA_RESPONSE_INVALID") from None

    async def get_ticket(self, key):
        return self.parse_ticket(
            await self.call(
                "GET", self.issue_path(key), params={"fields": "status,project,updated,labels"}
            )
        )

    async def find_by_correlation(self, label):
        if not LABEL.fullmatch(label):
            raise TicketError("JIRA_CORRELATION_INVALID")
        body = {
            "jql": f'project = "{self.project}" AND labels = "{label}"',
            "maxResults": 2,
            "fields": ["status", "project", "updated", "labels"],
        }
        matches = []
        for _ in range(20):
            data = await self.call("POST", "search/jql", json=body)
            matches.extend(data.get("issues", []))
            if len(matches) > 1:
                raise TicketError("JIRA_CORRELATION_CONFLICT")
            token = data.get("nextPageToken")
            if not token:
                if not matches:
                    return None
                ticket = self.parse_ticket(matches[0])
                if label not in ticket.labels:
                    raise TicketError("JIRA_CORRELATION_MISMATCH")
                return ticket
            body["nextPageToken"] = token
        raise TicketError("JIRA_SEARCH_LIMIT")

    async def pages(self, path, field):
        offset = 0
        for _ in range(30):
            page = await self.call("GET", path, params={"startAt": offset, "maxResults": 50})
            items = page.get(field, [])
            yield items
            offset += len(items)
            if not items or page.get("isLast") or offset >= page.get("total", offset):
                return
        raise TicketError("JIRA_PAGE_LIMIT")

    async def create_fields(self, severity):
        candidates = []
        begin = f"issue/createmeta/{self.project}/issuetypes"
        async for items in self.pages(begin, "issueTypes"):
            candidates.extend(row for row in items if row["name"] == self.issue_type)
        if len(candidates) != 1 or not str(candidates[0]["id"]).isdigit():
            raise TicketError("JIRA_ISSUE_TYPE_INVALID")
        issue_type = str(candidates[0]["id"])
        priority = self.priorities.get(severity)
        fields = {"project", "issuetype", "summary", "description", "labels", "priority"}
        listed = {}
        async for items in self.pages(f"{begin}/{issue_type}", "fields"):
            listed.update({row.get("fieldId", row.get("key")): row for row in items})
        for key, row in listed.items():
            if key not in fields and row.get("required") and not row.get("hasDefaultValue"):
                raise TicketError("JIRA_REQUIRED_FIELDS")
        if not {"description", "labels", "priority"}.issubset(listed):
            raise TicketError("JIRA_REQUIRED_FIELDS")
        allowed = listed["priority"].get("allowedValues") or []
        if not priority or (allowed and not any(str(value["id"]) == priority for value in allowed)):
            raise TicketError("JIRA_PRIORITY_INVALID")
        return {
            "project": {"key": self.project},
            "issuetype": {"id": issue_type},
            "priority": {"id": priority},
        }

    async def create_ticket(self, label, summary, description, severity):
        fields = await self.create_fields(severity)
        created = await self.call(
            "POST",
            "issue",
            mutation=True,
            json={
                "fields": {
                    **fields,
                    "summary": summary,
                    "description": description,
                    "labels": ["skupulse", label],
                }
            },
        )
        try:
            return await self.get_ticket(created["key"])
        except (KeyError, TicketError):
            raise TicketError("JIRA_CREATE_UNVERIFIED", ambiguous=True) from None

    async def find_comment(self, key, marker):
        async for comments in self.pages(f"{self.issue_path(key)}/comment", "comments"):
            for comment in comments:
                for node in comment.get("body", {}).get("content", []):
                    if any(part.get("text") == marker for part in node.get("content", [])):
                        return True
        return False

    async def add_comment(self, key, marker, body):
        document = {**body, "content": [*body["content"], *adf(marker)["content"]]}
        await self.call(
            "POST", f"{self.issue_path(key)}/comment", mutation=True, json={"body": document}
        )

    async def get_transitions(self, key):
        data = await self.call("GET", f"{self.issue_path(key)}/transitions")
        return {str(row["id"]): str(row["to"]["id"]) for row in data.get("transitions", [])}

    async def transition(self, key, transition_id):
        await self.call(
            "POST",
            f"{self.issue_path(key)}/transitions",
            mutation=True,
            json={"transition": {"id": transition_id}},
        )
