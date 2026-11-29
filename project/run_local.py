"""EstateFlow local runner.

Spins up the complete local disposable stack (PostgreSQL 17, RabbitMQ, S3 fixture,
mock OIDC identity provider, Property service, Engagement service, Agent API,
Agent dispatcher, Agent worker, and Next.js frontend).
"""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "project" / "frontend"
COMPOSE = [
    "docker", "compose", "-p", "estateflow-local",
    "-f", "project/compose.yaml",
    "-f", "project/compose.test.yaml",
    "-f", "project/compose.identity-test.yaml",
    "--profile", "identity",
    "--profile", "agent-tests",
]
MIGRATOR = "postgresql://estateflow_migrator:disposable-migration@127.0.0.1:55432/estateflow_test"
RUNTIME = "postgresql://estateflow_engagement:disposable-engagement"
SETTINGS = {
    "AUTH_URL": "http://127.0.0.1:3000",
    "AUTH_SECRET": "estateflow-local-playwright-session-secret-never-for-hosting",
    "ESTATEFLOW_TEST_IDENTITY_STACK": "1",
    "ESTATEFLOW_TEST_ALLOW_HTTP_ISSUER": "1",
    "ESTATEFLOW_COGNITO_ISSUER": "http://identity-fixture:47121",
    "ESTATEFLOW_COGNITO_LOGIN_ORIGIN": "http://identity-fixture:47121",
    "ESTATEFLOW_COGNITO_CLIENT_ID": "estateflow-fixture-client",
    "ESTATEFLOW_COGNITO_CLIENT_SECRET": "estateflow-fixture-client-secret",
    "ESTATEFLOW_FRONTEND_TO_ENGAGEMENT_TOKEN": "estateflow-fixture-frontend-token",
    "ESTATEFLOW_FRONTEND_TO_PROPERTY_TOKEN": "estateflow-fixture-frontend-to-property-token",
    "ESTATEFLOW_PROPERTY_TO_ENGAGEMENT_TOKEN": "estateflow-fixture-property-to-engagement-token",
    "ESTATEFLOW_FRONTEND_TO_AGENT_TOKEN": "estateflow-fixture-frontend-to-agent-token",
    "ESTATEFLOW_AGENT_TO_PROPERTY_TOKEN": "estateflow-fixture-agent-to-property-token",
    "ESTATEFLOW_WORKER_TO_PROPERTY_TOKEN": "estateflow-fixture-worker-to-property-token",
    "ESTATEFLOW_SHOWCASE_WORKER_TO_PROPERTY_TOKEN": "estateflow-fixture-showcase-worker-to-property-token",
    "ESTATEFLOW_AGENT_TO_ENGAGEMENT_TOKEN": "estateflow-fixture-agent-to-engagement-token",
    "ESTATEFLOW_ENGAGEMENT_TO_PROPERTY_TOKEN": "estateflow-fixture-engagement-to-property-token",
    "ESTATEFLOW_PROPERTY_BASE_URL": "http://property-service:8000",
    "ESTATEFLOW_ENGAGEMENT_BASE_URL": "http://engagement-service:8000",
    "ESTATEFLOW_ENGAGEMENT_DATABASE_URL": f"{RUNTIME}@db:5432/estateflow_test",
    "ESTATEFLOW_TEST_ENGAGEMENT_DATABASE_URL": f"{RUNTIME}@127.0.0.1:55432/estateflow_test",
    "ESTATEFLOW_TEST_MIGRATOR_DATABASE_URL": MIGRATOR,
    "ESTATEFLOW_TEST_PROPERTY_DATABASE_URL": "postgresql://estateflow_property:disposable-property@127.0.0.1:55432/estateflow_test",
    "ESTATEFLOW_AGENT_DATABASE_URL": "postgresql://estateflow_agent:disposable-agent@127.0.0.1:55432/estateflow_test",
    "ESTATEFLOW_EXECUTION_SCOPE": "ci",
    "ESTATEFLOW_AGENT_BROKER_URL": "amqp://estateflow_fixture:disposable-amqp@127.0.0.1:5679//",
    "ESTATEFLOW_DATABASE_URL": MIGRATOR.replace("postgresql:", "postgresql+psycopg:", 1),
}


def get_env():
    env = os.environ.copy() | SETTINGS
    codex_deps = str(ROOT / ".venv" / ".codex-test-deps")
    if Path(codex_deps).exists():
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{codex_deps}{os.pathsep}{existing}" if existing else codex_deps
    return env


def run(*args, stdin=None, check=True, timeout=300):
    cmd = list(args)
    return subprocess.run(
        cmd,
        cwd=str(ROOT),
        env=get_env(),
        stdin=stdin,
        check=check,
        timeout=timeout,
    )


def psql(user, *args, script=None):
    command = [*COMPOSE, "exec", "-T", "db", "psql", "-X", "-U", user,
               "-d", "estateflow_test", "-v", "ON_ERROR_STOP=1"]
    if script:
        with (ROOT / "infra/aws" / script).open("rb") as sql:
            run(*command, *args, stdin=sql)
    else:
        run(*command, *args)


def wait_for_endpoint(url, timeout_secs=60, name="endpoint"):
    deadline = time.monotonic() + timeout_secs
    while time.monotonic() < deadline:
        try:
            with urlopen(url, timeout=2) as response:
                if response.status in (200, 204):
                    return True
        except Exception:
            time.sleep(1)
    return False


def up():
    python = sys.executable
    print("==> Starting PostgreSQL 17 test database...")
    run(*COMPOSE, "up", "-d", "--wait", "db")

    print("==> Running Alembic schema migrations...")
    run(python, "-m", "alembic", "-c", "project/alembic.ini", "upgrade", "head")

    print("==> Provisioning runtime roles and grants...")
    psql("postgres", script="provision-engagement-runtime.sql")
    psql("postgres",
         "-c", "ALTER ROLE estateflow_engagement PASSWORD 'disposable-engagement'",
         "-c", "REVOKE CONNECT, TEMPORARY ON DATABASE estateflow_test FROM PUBLIC")
    psql("estateflow_migrator", script="grant-engagement-runtime.sql")
    psql("postgres", script="provision-property-runtime.sql")
    psql("postgres", "-c", "ALTER ROLE estateflow_property PASSWORD 'disposable-property'")
    psql("estateflow_migrator", script="grant-property-runtime.sql")
    psql("postgres", script="provision-agent-runtime.sql")
    psql("postgres", "-c", "ALTER ROLE estateflow_agent PASSWORD 'disposable-agent'")
    psql("estateflow_migrator", script="grant-agent-runtime.sql")

    print("==> Loading listings fixtures and assertions...")
    psql("estateflow_migrator", "-f", "/fixtures/listings.sql", "-f", "/checks/assert_database.sql")

    print("==> Starting RabbitMQ message broker...")
    run(*COMPOSE, "up", "-d", "--wait", "agent-test-broker")

    print("==> Building and starting all application services...")
    run(*COMPOSE, "up", "-d", "--wait")

    print("==> Waiting for frontend to become ready...")
    if wait_for_endpoint("http://127.0.0.1:3000/", timeout_secs=45, name="Frontend"):
        print("Frontend is online at http://127.0.0.1:3000/")
    else:
        print("Warning: Frontend timed out waiting for ready status.")

    print("\n" + "=" * 60)
    print("EstateFlow is RUNNING locally!")
    print("=" * 60)
    print("Endpoints:")
    print("  - Frontend:         http://localhost:3000 or http://127.0.0.1:3000")
    print("  - Property Service: http://127.0.0.1:8000/health")
    print("  - Agent API:        http://127.0.0.1:8002/health")
    print("  - S3 Fixture:       http://127.0.0.1:47122/health")
    print("  - Identity Fixture: http://127.0.0.1:47121/")
    print("  - PostgreSQL 17:    127.0.0.1:55432 (db: estateflow_test)")
    print("  - RabbitMQ Broker:  127.0.0.1:5679")
    print("\nHow to sign in in your browser:")
    print("  The mock identity fixture runs at hostname `identity-fixture:47121`.")
    print("  Option A (Quickest, no admin required):")
    print("    Launch your browser with host resolution for identity-fixture:")
    print("      msedge.exe 'http://localhost:3000' --host-resolver-rules='MAP identity-fixture 127.0.0.1'")
    print("      or chrome.exe 'http://localhost:3000' --host-resolver-rules='MAP identity-fixture 127.0.0.1'")
    print("  Option B (System-wide, requires elevated PowerShell):")
    print("    Add `127.0.0.1 identity-fixture` to C:\\Windows\\System32\\drivers\\etc\\hosts")
    print("    Then open http://localhost:3000 in any browser normally.")
    print("\nTo stop the stack:")
    print("  python project/run_local.py down")
    print("=" * 60 + "\n")


def down():
    print("==> Stopping and removing local containers...")
    run(*COMPOSE, "down", "--volumes", "--timeout", "5")
    print("EstateFlow local stack has been stopped.")


def status():
    run(*COMPOSE, "ps")


def logs(service=None):
    cmd = [*COMPOSE, "logs", "--tail", "100"]
    if service:
        cmd.append(service)
    run(*cmd)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Manage EstateFlow local stack")
    parser.add_argument("command", nargs="?", default="up", choices=["up", "down", "status", "logs"],
                        help="Command to run (default: up)")
    parser.add_argument("service", nargs="?", default=None, help="Service name for logs")
    args = parser.parse_args()

    if args.command == "up":
        up()
    elif args.command == "down":
        down()
    elif args.command == "status":
        status()
    elif args.command == "logs":
        logs(args.service)
