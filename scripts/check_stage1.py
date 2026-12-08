"""Run acceptance against isolated Compose projects and volumes."""

import argparse
import json
import os
import shutil
import socket
import subprocess
from datetime import datetime
from http.cookiejar import CookieJar
from ipaddress import IPv4Network
from pathlib import Path
from secrets import token_hex, token_urlsafe
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.error import URLError
from urllib.request import HTTPCookieProcessor, Request, build_opener, urlopen

ROOT = Path(__file__).resolve().parents[1]


def compose_files(base_file, directory, networks):
    files = ["-f", str(ROOT / base_file)]
    pool = os.environ.get("SKU_STAGE1_NETWORK_POOL")
    if pool:
        subnets = iter(IPv4Network(pool).subnets(prefixlen_diff=1))
        override = {
            "networks": {
                network: {"ipam": {"config": [{"subnet": str(next(subnets))}]}}
                for network in networks
            },
        }
        path = directory / "networks.json"
        path.write_text(json.dumps(override), encoding="utf-8")
        files.extend(["-f", str(path)])
    return files


def integration(directory, suite="integration"):
    compose = [
        "docker",
        "compose",
        "--project-name",
        f"skupulse-integration-{token_hex(5)}",
        *compose_files("compose.test.yaml", directory, ("default",)),
    ]
    if suite == "coverage":
        steps = [
            "coverage run --data-file=/tmp/sku-coverage --source=app "
            "-m pytest -q tests/unit tests/integration",
            "coverage report --data-file=/tmp/sku-coverage --fail-under=75",
            "coverage report --data-file=/tmp/sku-coverage "
            '--include="app/domain/*,app/analytics/*,app/incidents/*" --fail-under=85',
        ]
        command = ["integration", "sh", "-ec", " && ".join(steps)]
    elif suite == "benchmark":
        limits = directory / "benchmark-limits.json"
        limits.write_text(
            json.dumps(
                {
                    "services": {
                        service: {"cpus": 2, "mem_limit": "4g"}
                        for service in ("test-db", "integration")
                    }
                }
            ),
            encoding="utf-8",
        )
        compose.extend(["-f", str(limits)])
        command = [
            "-e",
            "SKU_RUN_BENCHMARK=1",
            "integration",
            "python",
            "-m",
            "pytest",
            "-q",
            "-s",
            "tests/integration/test_benchmark.py",
        ]
    else:
        command = ["integration"]
    try:
        subprocess.run(
            [*compose, "run", "--rm", "--build", *command],
            cwd=ROOT,
            check=True,
        )
    finally:
        subprocess.run(
            [*compose, "down", "--volumes", "--remove-orphans"],
            cwd=ROOT,
            check=False,
        )


def health(base):
    deadline = monotonic() + 90
    while True:
        try:
            for path in ("live", "ready"):
                with urlopen(f"{base}/api/v1/health/{path}", timeout=3) as response:
                    assert response.status == 200
                    assert json.load(response)["status"] == "ok"
            return
        except (TimeoutError, URLError):
            if monotonic() >= deadline:
                raise
            sleep(1)


def persistence(compose, environment, base):
    client = build_opener(HTTPCookieProcessor(CookieJar()))
    with client.open(
        Request(
            f"{base}/api/v1/auth/login",
            data=b"{}",
            headers={"Content-Type": "application/json", "Origin": base},
        ),
        timeout=5,
    ) as response:
        assert response.status == 200
    sql = (
        "UPDATE workspaces SET demo_as_of = demo_as_of + interval '37 hours' "
        "RETURNING id::text || '|' || demo_as_of::text"
    )
    psql = [*compose, "exec", "-T", "db", "psql", "-U", "skupulse", "-d", "skupulse", "-At"]
    updated = subprocess.check_output([*psql, "-c", sql], cwd=ROOT, env=environment, text=True)
    subprocess.run([*compose, "run", "--rm", "migrate"], cwd=ROOT, env=environment, check=True)
    subprocess.run([*compose, "restart", "db"], cwd=ROOT, env=environment, check=True)
    health(base)
    subprocess.run(
        [*compose, "restart", "api", "worker", "web"],
        cwd=ROOT,
        env=environment,
        check=True,
    )
    health(base)
    running = subprocess.check_output(
        [*compose, "ps", "--status", "running", "--services"],
        cwd=ROOT,
        env=environment,
        text=True,
    )
    assert {"api", "db", "web", "worker"} <= set(running.splitlines())
    current = subprocess.check_output(
        [*psql, "-c", "SELECT id::text || '|' || demo_as_of::text FROM workspaces"],
        cwd=ROOT,
        env=environment,
        text=True,
    )
    assert current.strip() == updated.splitlines()[0]
    with client.open(f"{base}/api/v1/settings", timeout=5) as response:
        assert response.status == 200
        expected = datetime.fromisoformat(current.strip().partition("|")[2])
        assert datetime.fromisoformat(json.load(response)["as_of"]) == expected
    print("PASS: repeated migration, persisted workspace/clock and demo session after restart")


def backup_restore(compose, environment):
    pg = [*compose, "exec", "-T", "db"]
    database = "skupulse_restore_test"
    archive = "/tmp/skupulse-acceptance.dump"
    counts = (
        "SELECT (SELECT count(*) FROM workspaces), (SELECT count(*) FROM listings), "
        "(SELECT count(*) FROM daily_metrics), (SELECT count(*) FROM incidents), "
        "(SELECT count(*) FROM audit_events), (SELECT count(*) FROM alembic_version)"
    )
    before = subprocess.check_output(
        [*pg, "psql", "-U", "skupulse", "-d", "skupulse", "-At", "-c", counts],
        cwd=ROOT,
        env=environment,
    )
    subprocess.run(
        [*pg, "pg_dump", "-U", "skupulse", "-d", "skupulse", "-Fc", "-f", archive],
        cwd=ROOT,
        env=environment,
        check=True,
    )
    try:
        subprocess.run(
            [*pg, "createdb", "-U", "skupulse", database], cwd=ROOT, env=environment, check=True
        )
        subprocess.run(
            [*pg, "pg_restore", "--exit-on-error", "-U", "skupulse", "-d", database, archive],
            cwd=ROOT,
            env=environment,
            check=True,
        )
        after = subprocess.check_output(
            [*pg, "psql", "-U", "skupulse", "-d", database, "-At", "-c", counts],
            cwd=ROOT,
            env=environment,
        )
        assert before == after
        print("PASS: restored the demo backup into a separate PostgreSQL database")
    finally:
        subprocess.run(
            [*pg, "dropdb", "-U", "skupulse", "--if-exists", database],
            cwd=ROOT,
            env=environment,
            check=False,
        )


def check_runtime_role(compose, environment):
    sql = (
        "SELECT current_user, rolsuper, rolcreatedb, rolcreaterole, "
        "has_schema_privilege(current_user, 'public', 'CREATE'), "
        "has_table_privilege(current_user, 'alembic_version', 'UPDATE') "
        "FROM pg_roles WHERE rolname = current_user"
    )
    command = [
        *compose,
        "exec",
        "-T",
        "db",
        "psql",
        "-d",
        "skupulse",
        "-At",
        "-U",
        "skupulse_runtime",
        "-c",
        sql,
    ]
    result = subprocess.check_output(command, cwd=ROOT, env=environment, text=True)
    assert result.strip() == "skupulse_runtime|f|f|f|f|f", result


def browser(mode, directory, *, stage=1, scenarios_only=False):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    base = f"http://localhost:{port}"
    environment = dict(os.environ)
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            environment.pop(line.split("=", 1)[0], None)
    environment.update(
        APP_MODE=mode,
        APP_BASE_URL=base,
        SKUPULSE_WEB_PORT=str(port),
        SESSION_SECRET=token_urlsafe(48),
        ADMIN_PASSWORD=token_urlsafe(32),
        POSTGRES_PASSWORD="",
        POSTGRES_HOST_AUTH_METHOD="trust",
        SKU_E2E_URL=base,
        SKU_E2E_MODE=mode,
    )
    if stage >= 10:
        owner_password, runtime_password = token_urlsafe(32), token_urlsafe(32)
        environment.update(
            POSTGRES_PASSWORD=owner_password,
            POSTGRES_HOST_AUTH_METHOD="scram-sha-256",
            MIGRATION_DATABASE_URL=f"postgresql+asyncpg://skupulse:{owner_password}@db/skupulse",
            DATABASE_URL=f"postgresql+asyncpg://skupulse_runtime:{runtime_password}@db/skupulse",
            PROVISION_DB_RUNTIME="true",
        )
    environment["SKU_E2E_PASSWORD"] = environment["ADMIN_PASSWORD"]
    environment["SKU_E2E_SESSION_SECRET"] = environment["SESSION_SECRET"]
    compose = [
        "docker",
        "compose",
        "--env-file",
        ".env.example",
        "--project-name",
        f"skupulse-{mode}-{token_hex(5)}",
        *compose_files("compose.yaml", directory, ("data", "edge")),
    ]
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if npm is None:
        raise SystemExit("npm is required for browser acceptance")
    try:
        subprocess.run([*compose, "config", "--quiet"], cwd=ROOT, env=environment, check=True)
        subprocess.run(
            [*compose, "up", "--build", "--wait", "--wait-timeout", "120"],
            cwd=ROOT,
            env=environment,
            check=True,
        )
        health(base)
        if stage >= 10:
            check_runtime_role(compose, environment)
        published = subprocess.check_output(
            [*compose, "port", "web", "8080"],
            cwd=ROOT,
            env=environment,
            text=True,
        ).strip()
        assert published == f"127.0.0.1:{port}"
        subprocess.run(
            [npm, "run", "e2e", "--", "--grep", "@stage9" if scenarios_only else f"@{mode}"],
            cwd=ROOT / "frontend",
            env=environment,
            check=True,
        )
        if mode == "demo" and not scenarios_only:
            # Run simulator coverage before the catalog suite adds CSV data to this stack.
            regressions = list(range(min(stage, 6), 1, -1))
            if stage >= 7:
                regressions.insert(-1, 7)
            if stage >= 8:
                regressions.insert(-2, 8)
            for regression in regressions:
                subprocess.run(
                    [npm, "run", "e2e", "--", "--grep", f"@stage{regression}"],
                    cwd=ROOT / "frontend",
                    env=environment,
                    check=True,
                )
            persistence(compose, environment, base)
            if stage >= 10:
                backup_restore(compose, environment)
    except (AssertionError, OSError, subprocess.CalledProcessError):
        subprocess.run([*compose, "ps", "-a"], cwd=ROOT, env=environment, check=False)
        subprocess.run(
            [*compose, "logs", "--tail", "25"],
            cwd=ROOT,
            env=environment,
            check=False,
        )
        raise
    finally:
        subprocess.run(
            [*compose, "down", "--volumes", "--remove-orphans"],
            cwd=ROOT,
            env=environment,
            check=False,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "suite",
        choices=[
            "integration",
            "coverage",
            "benchmark",
            "browser",
            "browser-stage-2",
            "browser-stage-3",
            "browser-stage-4",
            "browser-stage-5",
            "browser-stage-6",
            "browser-stage-7",
            "browser-stage-8",
            "browser-stage-9",
            "browser-stage-10",
            "demo-check",
        ],
    )
    args = parser.parse_args()
    subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"], check=True, cwd=ROOT)
    with TemporaryDirectory(prefix="skupulse-check-") as directory:
        if args.suite in ("integration", "coverage", "benchmark"):
            integration(Path(directory), args.suite)
        elif args.suite == "demo-check":
            browser("demo", Path(directory), stage=9, scenarios_only=True)
        else:
            stage = 1 if args.suite == "browser" else int(args.suite.rsplit("-", 1)[-1])
            browser("demo", Path(directory), stage=stage)
            browser("local", Path(directory), stage=stage)
            if stage >= 9:
                browser("demo", Path(directory), stage=stage, scenarios_only=True)


if __name__ == "__main__":
    main()
