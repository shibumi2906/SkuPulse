import argparse
import asyncio
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel

from app.config import Settings, load_settings
from app.connectors.csv import parse_upload
from app.connectors.imports import commit_upload, preview_upload
from app.connectors.synthetic import seed_demo_accounts
from app.db import database
from app.domain.data import Dataset, ImportStatus
from app.models.foundation import Workspace
from app.repositories.catalog import lock_workspace, scoped_account
from app.workspaces import WORKSPACE_ID, business_clock


async def seed(settings: Settings):
    engine, sessions = database(settings)
    try:
        async with sessions.begin() as db:
            if settings.app_mode != "demo":
                raise SystemExit("Synthetic seed requires demo mode.")
            workspace = await lock_workspace(db, WORKSPACE_ID)
            await seed_demo_accounts(
                db, WORKSPACE_ID, business_clock(settings, workspace).now(), settings.demo_seed
            )
    finally:
        await engine.dispose()


async def process(settings, args) -> tuple[BaseModel, bool]:
    with args.file.open("rb") as source:
        content = source.read(settings.max_import_bytes + 1)
    if len(content) > settings.max_import_bytes:
        raise SystemExit("The selected file exceeds the configured size limit.")
    upload = parse_upload(content, args.dataset, args.file.name, settings.max_import_rows)
    if args.command == "import" and args.expected_hash != upload.content_sha256:
        raise SystemExit("The file changed. Validate it again before importing.")
    engine, sessions = database(settings)
    try:
        async with sessions.begin() as db:
            workbook = (
                await lock_workspace(db, WORKSPACE_ID)
                if args.command == "import"
                else await db.get(
                    Workspace,
                    WORKSPACE_ID,
                )
            )
            account = await scoped_account(db, WORKSPACE_ID, args.account_id)
            if account is None or not account.enabled:
                raise SystemExit("The account is unavailable in this installation.")
            as_of = business_clock(settings, workbook).now()
            if args.command == "validate":
                report = await preview_upload(
                    db, account, upload, as_of, settings.app_mode == "demo"
                )
                return report, report.error_count == 0
            result = await commit_upload(
                db,
                account,
                upload,
                args.dataset,
                as_of,
                settings.app_mode == "demo",
            )
            return result, result.status == ImportStatus.SUCCEEDED
    finally:
        await engine.dispose()


def main():
    parser = argparse.ArgumentParser(description="Seed, validate and import SkuPulse catalog data.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("seed")
    for name in ("validate", "import"):
        command = commands.add_parser(name)
        command.add_argument("file", type=Path)
        command.add_argument("--account-id", type=UUID, required=True)
        command.add_argument("--dataset", type=Dataset, choices=list(Dataset))
        if name == "import":
            command.add_argument("--expected-hash", required=True)
    args = parser.parse_args()
    settings = load_settings()
    if args.command == "seed":
        asyncio.run(seed(settings))
    else:
        result, valid = asyncio.run(process(settings, args))
        print(result.model_dump_json(indent=2))
        if not valid:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
