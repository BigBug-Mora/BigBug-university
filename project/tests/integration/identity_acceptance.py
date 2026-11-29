"""Run frontend, identity, listing and photo acceptance on a disposable stack."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic, sleep
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[3]
FRONTEND = ROOT / "project/frontend"
COMPOSE = [
    "docker", "compose", "-p", "estateflow-identity-test",
    "-f", "project/compose.yaml", "-f", "project/compose.test.yaml",
    "-f", "project/compose.identity-test.yaml", "--profile", "identity", "--profile", "agent-tests",
]
MIGRATOR = "postgresql://estateflow_migrator:disposable-migration@127.0.0.1:55432/estateflow_test"
RUNTIME = "postgresql://estateflow_engagement:disposable-engagement"
TEST_SETTINGS = {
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


def run(*args, cwd=ROOT, stdin=None, check=True, timeout=120, environment=None):
    return subprocess.run(
        args, cwd=cwd, env=os.environ | TEST_SETTINGS | (environment or {}),
        stdin=stdin, check=check, timeout=timeout,
    )


def psql(user, *args, script=None):
    command = [*COMPOSE, "exec", "-T", "db", "psql", "-X", "-U", user,
               "-d", "estateflow_test", "-v", "ON_ERROR_STOP=1"]
    if script:
        with (ROOT / "infra/aws" / script).open("rb") as sql:
            run(*command, *args, stdin=sql)
    else:
        run(*command, *args)


def wait_for_frontend():
    deadline = monotonic() + 30
    while monotonic() < deadline:
        try:
            with urlopen(f"{TEST_SETTINGS['AUTH_URL']}/", timeout=2) as response:
                if response.status == 200:
                    return
        except OSError:
            sleep(1)
    raise RuntimeError("Frontend did not become ready.")


def reset_stack():
    run(*COMPOSE, "down", "--volumes", "--timeout", "5", timeout=45)


def prepare_database(python):
    run(*COMPOSE, "up", "-d", "--wait", "db")
    run(python, "-m", "alembic", "-c", "project/alembic.ini", "upgrade", "head")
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
    psql("estateflow_migrator", "-f", "/fixtures/listings.sql", "-f", "/checks/assert_database.sql")
    run(python, "-m", "alembic", "-c", "project/alembic.ini", "upgrade", "head")
    run(python, "-m", "alembic", "-c", "project/alembic.ini", "current", "--check-heads")


def start_manual_stack():
    reset_stack()
    try:
        prepare_database(sys.executable)
        run(*COMPOSE, "up", "--build", "-d", "--wait", timeout=600)
        wait_for_frontend()
    except (Exception, KeyboardInterrupt):
        reset_stack()
        raise
    print(f"Disposable test stack is running at {TEST_SETTINGS['AUTH_URL']}.")


def main():
    python = sys.executable
    npm = ("cmd.exe", "/d", "/c", "npm.cmd") if os.name == "nt" else ("npm",)
    try:
        reset_stack()
        for script in ("lint", "build", "typecheck", "test:e2e"):
            run(*npm, "run", script, cwd=FRONTEND, timeout=360,
                environment={"ESTATEFLOW_TEST_IDENTITY_STACK": "0", "NEXT_TELEMETRY_DISABLED": "1"})
        prepare_database(python)
        run(*COMPOSE, "up", "-d", "--wait", "agent-test-broker", timeout=240)
        run("docker", "build", "-f", "project/services/agent/Dockerfile", "-t", "estateflow-agent-test", "project", timeout=600)
        for service in ("property", "engagement"):
            run(python, "-W", "error::ResourceWarning", "-m", "unittest", "discover",
                "-s", f"project/services/{service}/tests", "-v")
        if os.name == "nt":
            # Run POSIX prefork/SIGKILL worker resilience tests in the Linux agent container on Windows hosts.
            agent_tests = sorted(
                path.stem for path in (ROOT / "project/services/agent/tests").glob("test_*.py")
                if path.stem != "test_resilience_and_isolation"
            )
            run(python, "-W", "error::ResourceWarning", "-m", "unittest",
                *[f"project.services.agent.tests.{name}" for name in agent_tests], "-v")
            run(
                "docker", "run", "--rm",
                "--network", "estateflow-identity-test_default",
                "-e", "ESTATEFLOW_AGENT_DATABASE_URL=postgresql://estateflow_agent:disposable-agent@db:5432/estateflow_test",
                "-e", "ESTATEFLOW_AGENT_BROKER_URL=amqp://estateflow_fixture:disposable-amqp@agent-test-broker:5672//",
                "-e", "PYTHONPATH=/app",
                "-v", f"{ROOT / 'project/services/agent/tests'}:/app/project/services/agent/tests:ro",
                "estateflow-agent-test",
                "python", "-W", "error::ResourceWarning", "-m", "unittest",
                "project.services.agent.tests.test_resilience_and_isolation", "-v",
                timeout=240,
            )
        else:
            run(python, "-W", "error::ResourceWarning", "-m", "unittest", "discover",
                "-s", "project/services/agent/tests", "-v")
        run(*COMPOSE, "up", "--build", "-d", "--wait", timeout=600)
        wait_for_frontend()
        # Verify Phase 12 Buyer Chat works with RabbitMQ and job workers stopped.
        run(*COMPOSE, "stop", "--timeout", "5", "rabbitmq", "agent-dispatcher", "agent-worker", timeout=30)
        run(*npm, "exec", "--", "playwright", "test", "tests/buyer-chat-stack.spec.ts", cwd=FRONTEND, timeout=240)
        run(*COMPOSE, "up", "-d", "--wait", "rabbitmq", "agent-dispatcher", "agent-worker", timeout=120)
        run(python, "-W", "error::ResourceWarning", "-m", "project.tests.integration.jobs_acceptance", timeout=240)
        run(*npm, "run", "test:e2e", cwd=FRONTEND, timeout=480)
    except Exception:
        run(*COMPOSE, "logs", "--no-color", "--tail", "80", check=False, timeout=20)
        raise
    finally:
        reset_stack()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--serve", action="store_true", help="Start a fresh disposable stack for manual checks.")
    mode.add_argument("--stop", action="store_true", help="Stop and reset the disposable stack.")
    args = parser.parse_args()
    if args.serve:
        start_manual_stack()
    elif args.stop:
        reset_stack()
    else:
        main()
