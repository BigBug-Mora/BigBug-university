# EstateFlow

EstateFlow is a four-agent property marketplace MVP for the Innodata AI Catalyst ’26 University Track. Sellers prepare and publish houses, apartments, and land. Signed-in buyers search listings, ask questions, and request selected private details. Publication, seller answers, and disclosure grants require an explicit seller decision.

[Original proposal](docs/Proposal.docx) · [Workflow and architecture](docs/Workflow.md) · [Project details, disclosures, and verification](docs/PROJECT_DETAILS.md)

## Run the full MVP locally

Install Python 3.14, Node.js 24, and Docker with the Compose plugin. Start Docker and run these commands from the repository root in PowerShell.

```powershell
python -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -r project/requirements.txt -r project/services/property/tests/requirements.txt -r project/services/engagement/tests/requirements.txt -r project/services/agent/requirements.txt
Push-Location project/frontend
npm.cmd ci
npx.cmd playwright install chromium
Pop-Location
```

Run the automated acceptance suite. It prepares a disposable database, checks the service and browser workflows, and shuts down its test containers on exit.

```powershell
& $python project/tests/integration/identity_acceptance.py
```

To open the website for manual testing, start the disposable stack, load a fictional listing, and open separate seller and buyer sessions. The app URL is [127.0.0.1:3000](http://127.0.0.1:3000). The fixture path uses simulated identity, object storage, and agent responses and requires no cloud credentials.

```powershell
& $python project/tests/integration/identity_acceptance.py --serve
& $python -m project.tests.integration.workflow_evaluation_seed house-resolution
node project/frontend/tests/manual-browser.mjs
```

Find the published house using the town printed by the seed command. Ask about access road width as a buyer and confirm the inquiry. In the seller window, open Seller Assistant, select the inquiry, and enter “About 16 feet, near the gate.” Review and share the answer, then refresh the buyer's chat to see it. Press Ctrl+C in the browser launcher when finished and stop the disposable stack.

```powershell
& $python project/tests/integration/identity_acceptance.py --stop
```

Run the suite and manual stack in sequence. Both use the same disposable Compose project and reset its data. For more cases and sample outputs, see the [case sheets](Documentation/implementation/phase-16/phase16.1.md#case-sheets) and [project details](docs/PROJECT_DETAILS.md#sample-input-and-output).

## Run the frontend sign-in checks

The [frontend sign-in runbook](infra/runbooks/frontend-sign-in.md) covers the local browser tests, the three-service Compose stack, and Cognito callback and sign-out URLs.

## Run the Property service

From the repository root, create a virtual environment with Python 3.14 and activate it in your shell.

```sh
python -m venv .venv
```

In PowerShell, run `.venv\Scripts\Activate.ps1`. In Bash or Zsh, run `source .venv/bin/activate`.

```sh
python -m pip install -r project/requirements.txt
python project/main.py
```

From another terminal, request `http://127.0.0.1:8000/health`. The response is HTTP 200 with `{"status":"ok"}`.

```sh
curl -i http://127.0.0.1:8000/health
```

Use `curl.exe` in Windows PowerShell. The health endpoint checks that the process is running. It requires no environment variables, database, or cloud credentials.

## Run with Docker Compose

Stop the direct Python server with Ctrl+C before running Compose. Both publish port 8000 on loopback. With a running Linux Docker engine and Docker Compose, run these commands from the repository root.

```sh
docker compose -f project/compose.yaml up --build --detach --wait
curl -i http://127.0.0.1:8000/health
docker compose -f project/compose.yaml down
```

## Run the service test

With the virtual environment active and runtime dependencies installed, run these commands from the repository root.

```sh
python -m pip install -r project/services/property/tests/requirements.txt
python -m unittest discover -s project/services/property/tests
```

The suite verifies health and the protected identity route using signed local test identities and an HTTP resolver fixture.

## Verify the disposable database

From the repository root, activate the virtual environment and install `project/requirements.txt` as above. Start the PostgreSQL 17 test database with Docker Compose.

```sh
docker compose -p estateflow-db-test -f project/compose.test.yaml up -d --wait
```

Set the migration connection for this shell. These credentials belong to the disposable database on loopback.

```powershell
$env:ESTATEFLOW_DATABASE_URL = "postgresql+psycopg://estateflow_migrator:disposable-migration@127.0.0.1:55432/estateflow_test"
```

In Bash or Zsh, use `export` instead.

```sh
export ESTATEFLOW_DATABASE_URL="postgresql+psycopg://estateflow_migrator:disposable-migration@127.0.0.1:55432/estateflow_test"
```

Apply the schema, load the fictional listings, and check the results. The second upgrade should report no pending migration, and the final command should show the current migration head.

```sh
python -m alembic -c project/alembic.ini upgrade head
docker compose -p estateflow-db-test -f project/compose.test.yaml exec -T db psql -X -U estateflow_migrator -d estateflow_test -v ON_ERROR_STOP=1 -f /fixtures/listings.sql
docker compose -p estateflow-db-test -f project/compose.test.yaml exec -T db psql -X -U estateflow_migrator -d estateflow_test -v ON_ERROR_STOP=1 -f /checks/assert_database.sql
python -m alembic -c project/alembic.ini upgrade head
python -m alembic -c project/alembic.ini current --check-heads
```

Tear down the disposable project. Its database is stored in memory and resets when the container stops.

```sh
docker compose -p estateflow-db-test -f project/compose.test.yaml down
```

## Shared AWS development

Use the [shared AWS development runbook](infra/runbooks/shared-aws-development.md) for console setup, the private RDS tunnel, reviewed migrations, and the shared AWS RDS, Cognito, and S3 smoke checks.

Save and look up EstateFlow setup and test passwords in your local, Git-ignored `.env.rds-admin` file at the repository root. The [runbook lists the password keys and when to use them](infra/runbooks/shared-aws-development.md#local-passwords).
