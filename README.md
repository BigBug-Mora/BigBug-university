# EstateFlow

BigBug · Innodata AI Catalyst ’26 University Track · Phase 1

EstateFlow is a four-agent property marketplace MVP. Sellers prepare and publish houses, apartments, and land. Signed-in buyers search listings, ask questions, and request selected private details. Publication, seller answers, and disclosure grants require an explicit seller decision.

| Submission materials | Contents |
| --- | --- |
| [Original proposal](docs/Proposal.docx) | Competition proposal |
| [Workflow](docs/Workflow.md) | Architecture, agent handoffs, approval points, and recovery |
| [Manual judging walkthrough](docs/USER_WORKFLOWS.md) | Seller and buyer diagrams, local test steps, and expected results |
| [Project details](docs/PROJECT_DETAILS.md) | Objectives, technical design, AI disclosures, verification, and benchmark status |
| [Sample inputs and outputs](docs/samples/README.md) | Reproducible fictional inputs and recorded application excerpts |
| [Implementation roadmap](Documentation/implementation/roadmap.md) | Milestones, phase plans, and acceptance evidence |

## Run with AWS services

Start Docker Desktop, sign in with AWS (`aws login --profile estateflow-dev --region ap-south-1`), and run from the repository root in PowerShell to start the local Docker containers together with the AWS RDS tunnel, Cognito, and S3:

```powershell
.\infra\aws\start-dev.ps1
```

The website runs at [localhost:3000](http://localhost:3000). Keep the terminal open while using the app; press Ctrl+C to stop the stack and close the tunnel.

## Run the full MVP locally

Install Python 3.14, Node.js 24, and Docker with the Compose plugin and a Linux container engine. Start Docker and run these commands from the repository root in PowerShell. The local walkthrough needs no AWS or Anthropic credentials.

```powershell
python -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -r project/requirements.txt -r project/services/property/tests/requirements.txt -r project/services/engagement/tests/requirements.txt
Push-Location project/frontend
npm.cmd ci
npx.cmd playwright install chromium
Pop-Location
```

On macOS or Linux, use `python3.14` to create the environment, `.venv/bin/python` for the Python commands, `npm` and `npx` instead of the `.cmd` commands, and your shell's directory navigation commands. On Linux, run `npx playwright install --with-deps chromium` to install Chromium's system dependencies.

### Walk through the MVP

Follow the [manual judging walkthrough](docs/USER_WORKFLOWS.md) to test the complete seller and buyer workflows. The quick check below starts with a published house.

Start the disposable stack, load a fictional house, and open separate seller and buyer sessions. This path uses local identity and object-storage fixtures and deterministic agent responses. The website runs at [127.0.0.1:3000](http://127.0.0.1:3000). Stop any other EstateFlow instance using ports 3000, 8000, or 8002 before starting this stack.

```powershell
& $python project/tests/integration/identity_acceptance.py --serve
& $python -m project.tests.integration.workflow_evaluation_seed house-resolution
node project/frontend/tests/manual-browser.mjs
```

1. In the first buyer session, use the town printed by the seed command to find the house. Open Property Chat, ask “How wide is the access road?” and select **Ask the seller**.
2. In the seller session, open the matching listing in the workspace and select **Open Seller Assistant**. Select **Inquiry: Access road width**, enter “About 15 feet,” and send the message. Review the proposed answer and select **Share answer**.
3. Refresh the buyer's chat and inspect the seller's reply. Press Ctrl+C in the browser launcher when finished, then stop the disposable stack.

```powershell
& $python project/tests/integration/identity_acceptance.py --stop
```

To try listing preparation, natural-language search, or protected disclosure, use the [sample walkthroughs and outputs](docs/samples/README.md) and [case sheets](Documentation/implementation/phase-16/phase16.1.md#case-sheets).

### Run automated acceptance

Run the suite after stopping the manual stack. Both modes use the same disposable Compose project and reset its data. The suite checks database migrations, service behavior, job recovery, and browser workflows, then tears down its test containers.

```powershell
& $python project/tests/integration/identity_acceptance.py
```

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
