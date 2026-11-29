# EstateFlow sample inputs and outputs

These samples use fictional listings. The recorded excerpts come from application revision `0537c77` running against disposable identity and object-storage services with deterministic model responses. Transient identifiers are omitted. The [release checks](../../Documentation/implementation/phase-15/phase15.md) also record a separate rehearsal using Cognito, S3, RDS, and live Claude calls.

Start the [local walkthrough](../../README.md#walk-through-the-mvp) and run the indicated seed command from the repository root with the walkthrough's Python environment. Each command prints the fictional town and draft facts. A preparation case starts before the target exists. A resolution case starts with the target published.

## House preparation

```powershell
& $python -m project.tests.integration.workflow_evaluation_seed house-preparation
```

Create a house draft from the printed facts. Upload [the generated entrance photo](house-dark-entrance.png), wait for verification, select **Include photo 1 in draft**, and save the draft with access road width unset. Save the fixture phone `+12025550101` in **Phone 1** to meet the publication requirement.

Open Seller Assistant and select **Inspect saved draft**. After the checklist appears, select **Continue to showcase** and **Generate from saved draft**. Review and save the showcase, open its preview, and select **Publish listing**.

In the recorded run, the inspection job moved from `queued` to `succeeded` in one attempt. The showcase job then succeeded in one attempt. Its stored record references the inspection for the same input revision, and its output lists `access_road_width` as missing. [Case and acceptance criteria](../../Documentation/implementation/phase-16/phase16.1.md#house-preparation) · [Synthetic photo generator](../../project/tests/fixtures/inspection_scene.py)

## Plot search

```powershell
& $python -m project.tests.integration.workflow_evaluation_seed land-preparation
```

Create a plot of approximately 20 perches at LKR 350,000 per perch. Keep vehicle access unknown. Save the fixture phone in **Phone 1**, save or generate a showcase, and publish from the preview. As a buyer, filter for land in the fixture town with a maximum price of LKR 7,000,000 and vehicle access required.

The recorded search excerpt shows the calculated total and flags vehicle access for confirmation.

```json
{
  "property_type": "land",
  "entered_price": "350000.00",
  "price_area_unit": "perch",
  "land_area": "20.000000",
  "land_area_unit": "perch",
  "land_area_approximate": true,
  "total_asking_price": "7000000.00",
  "vehicle_access": null,
  "match_status": "needs_confirmation"
}
```

[Case and acceptance criteria](../../Documentation/implementation/phase-16/phase16.1.md#land-preparation)

## Property Chat

```powershell
& $python -m project.tests.integration.workflow_evaluation_seed house-resolution
```

As a buyer, open the published house in the fixture town and ask “How wide is the access road?”

> Access road width is not confirmed in the listing evidence yet. Would you like to ask the seller? (Ask the seller for the access road width in feet or metres.)

Confirm the offer to create the seller inquiry. The seller can share an attributed answer that the buyer receives in the original conversation. [Full walkthrough](../../README.md#walk-through-the-mvp) · [All six fictional cases and scoring criteria](../../project/tests/fixtures/workflow-evaluation-v1.json) · [End-to-end browser scenarios](../../project/frontend/tests/release-workflow-stack.spec.ts)
