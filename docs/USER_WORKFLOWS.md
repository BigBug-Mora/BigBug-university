# EstateFlow manual judging walkthrough

Run one fictional house through the seller and buyer workflows. Verify how the four agents use the same listing, where people approve changes, and what each signed-in buyer can see.

## Start the local MVP

Complete the [README setup](../README.md#run-the-full-mvp-locally), start Docker, and run these commands from the repository root in the same PowerShell session. The walkthrough uses deterministic agent responses and local identity and storage fixtures.

```powershell
& $python project/tests/integration/identity_acceptance.py --serve
& $python -m project.tests.integration.workflow_evaluation_seed house-preparation
node project/frontend/tests/manual-browser.mjs
```

Copy the unique town from the seed output. The launcher opens a **seller** workspace and three isolated buyer sessions at `http://127.0.0.1:3000`. Use the first buyer window as **Buyer A** and the second as **Buyer B**. Keep the launcher running during the walkthrough.

## Seller workflow

```mermaid
flowchart LR
    A["Create house draft and attach photo"] --> B["Ask Seller Agent to add room counts"]
    B --> C{"Confirm proposed changes?"}
    C -->|Yes| D["Inspect saved revision"]
    C -->|Revise| B
    D --> E["Generate and review showcase"]
    E --> F["Preview listing"]
    F --> G{"Publish listing?"}
    G -->|Yes| H["Listing appears in buyer search"]
    G -->|Edit| E
```

1. In the seller workspace, choose **House** and select **Create draft**. Enter the district and town from the seed output. Set **Price basis** to total and enter **LKR 16,500,000**. Set land area to **14 perches**, floor area to **2,100 sq ft**, and vehicle access to confirmed. Leave access road width, bedroom count, and bathroom count unset.
2. Upload the [fictional entrance photo](samples/house-dark-entrance.png). Wait for **Verified — ready to include**, select **Include photo 1 in draft**, and select **Save draft**. Enter the fixture number `+12025550101` under **Phone 1** and select **Save phone 1**.
3. Select **Open Seller Assistant**. Send “There are two bedrooms and one bathroom.” Review the draft proposal and select **Confirm changes**. Expect the proposed counts to be saved to the draft.
4. Select **Inspect saved draft**. The inspection checklist should flag the dark entrance photo and the unknown access road width. Select **Continue to showcase**, then **Generate from saved draft**. When **Review generated showcase** appears, open it, edit the headline, and select **Save showcase**.
5. Select **Preview showcase** and check that the edited headline and photo appear. In Buyer A’s search, filter by the unique town and verify that the house is still absent. Return to the seller preview and select **Publish listing**. Repeat the buyer search and verify that the edited listing appears.

## Buyer workflow

```mermaid
flowchart TD
    A["Search as Buyer A and open published house"] --> B["Open Property Chat"]
    B --> C{"Is the fact confirmed?"}
    C -->|Yes| D["Read the answer"]
    C -->|Missing| E["Confirm Ask the seller"]
    E --> F["Seller reviews and shares an answer"]
    F --> G["Buyer A sees reply in original chat"]
    A --> H["Request phone number"]
    H --> I["Seller selects and grants Phone 1"]
    I --> J["Buyer A opens protected result"]
    J --> K["Buyer B opens same URL and is denied"]
```

1. In Buyer A’s window, set **Property type** to **House**, enter the seeded **Town**, set **Maximum price** to `17000000`, and choose **Confirmed only** under **Vehicle access**. Select **Apply filters**. Open the matching house and select **Back to Search** once to verify that the filters and result are restored.
2. Reopen the house and select **Property Chat**. Ask “How wide is the access road?” Verify that the reply marks the width as unconfirmed. Select **Ask the seller** to submit the inquiry.
3. In the seller window, reopen **Seller Assistant** for this house and select **Inquiry: Access road width** as the reply target. Send “About 16 feet, near the gate.” Check the proposed answer and select **Share answer**. Refresh Buyer A’s chat and check that the original conversation shows the attributed answer with its approximation and qualifier. The public listing will show the width after the seller enables **Show access road width on the published page**, saves a matching showcase, and republishes.
4. In Buyer A’s listing page, select **Request phone number** and verify **Pending seller review**. Refresh the seller’s listing editor, find **Private disclosure requests**, select **Phone 1**, and select **Grant selected**.
5. Refresh Buyer A’s listing page and select **Open protected result**. Verify that it shows the fixture phone. Copy that result URL into the existing Buyer B window. Access should be denied, with the number absent from the page. The number should also be absent from the published listing page.

To start with an already published house, use `house-resolution` in place of `house-preparation` at startup and begin with the buyer workflow. [Additional sample inputs and outputs](samples/README.md) · [Technical workflow](Workflow.md)

## Stop the local MVP

Press Ctrl+C in the launcher terminal to close the browser sessions, then run the command below. It removes the disposable stack and its test data.

```powershell
& $python project/tests/integration/identity_acceptance.py --stop
```
