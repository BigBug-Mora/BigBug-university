# Phase 11.3 · Buyer Search UI and acceptance

[Phase 11](phase11.md) · [Frontend](../../mvp/containers/frontend/frontend.md) · [Phase 5 navigation](../phase-05/phase5.3.md) · [Phase 12 plan](../phase-12/phase12.md)

- [x] Add a natural-language form to the existing Buyer Search screen using a server-side Agent client and the Auth.js session. Preserve the manual filter form and its error behavior.
- [x] Restore interpreted filters and preferences through canonical search URLs and the existing listing link and sign-in flow. Show the criteria applied and explain matches and unknowns from Property.
- [x] Configure the interactive API for local and disposable Compose. Add a signed-in browser scenario for natural language, grounded results and Back to Search. Run the full phase gate and record the results.

## Acceptance

Run frontend lint, typecheck and build, then the full disposable stack command in the main phase plan. Confirm the Phase 5 structured UI still passes and browser navigation preserves Phase 12's future chat entry context.

## Local configuration

Use the existing identity settings plus the optional Agent settings in `project/.env.identity.example`. Set the three receiver-scoped Agent credentials, the Agent database URL with its existing runtime grants, a valid execution scope, and the Anthropic key. The model uses the configured ID or the documented default. Start the existing `identity` profile with `buyer-search`.

```sh
docker compose --env-file project/.env.identity -f project/compose.yaml \
  --profile identity --profile buyer-search up --build -d
```

For shared RDS, include `-f project/compose.identity-rds.yaml` and the existing RDS CA configuration. The `buyer-search` profile starts the interactive API without the job consumers. The disposable identity stack injects a fictional interpreter. The signed-in page retains manual filters if the interpreter is unavailable.

The browser submits the buyer's text once to the Agent API. After the Agent returns canonical criteria, the frontend redirects to the existing Buyer Search route and reloads Property's current published results. Pagination, reload, sign-in return, and listing navigation use the same structured query, including preferences.

## Verification

- `npm run lint`, `npm run build`, and `npm run typecheck` passed in `project/frontend`. `npm run test:e2e` passed all 14 standalone cases.
- The disposable Compose acceptance passed with 54 Property tests, 9 Engagement tests, the durable-job HTTP smoke and all 9 stack browser tests. The matching Agent test run passed all 31 tests in Linux. The local stack used alternate published ports to leave the existing development stack running.
- The new buyer scenario exercised the actual Agent HTTP and browser paths. It verified authentication, a clarification, two matching published IDs, exclusion of confirmed false vehicle access and drafts, an unknown-access result, preference outcomes, and Back to Search. The nested listing query retained the Phase 12 navigation contract.
