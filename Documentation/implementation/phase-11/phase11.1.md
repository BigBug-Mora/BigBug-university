# Phase 11.1 · Published search and preferences

[Phase 11](phase11.md) · [Phase 5 contract](../phase-05/phase5.md) · [Property service](../../mvp/containers/property-service/property-service.md)

- [ ] Reuse Property's typed search criteria for hard requirements and bounded optional preferences. Keep query validation and sorting at the Property boundary.
- [ ] Permit authenticated Agent callers to use the published search operation with the verified actor bearer. Preserve the existing Frontend caller and published detail behavior.
- [ ] Evaluate preferences against the same published facts and conversions as hard filters. Carry per-preference outcomes, keep unknowns distinguishable, and rank confirmed hard matches first across pagination.

## Acceptance

Use the Property runtime role and published fixtures to test access control, required vehicle access, optional criteria, normalized price and area, ordering and paging, and compatibility with existing structured search calls.
