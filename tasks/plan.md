# Implementation Plan: Stage 2 WHM Metrics

## Overview

Connect the completed WHM account client to the exporter and expose the initial
WHM-wide account and server metrics through `/metrics`. This stage deliberately
does not add refresh scheduling or snapshot caching; those decisions follow
metric-model review.

## Architecture Decisions

- Keep `whm_api_client.py` responsible for WHM command execution and account normalization.
- Put Prometheus text rendering in a separate module so it can be tested without invoking WHM or Flask.
- Preserve the existing single-account UAPI helpers while making `/metrics` serve the WHM-wide Stage 2 model.
- Omit optional metrics when the normalized account value is unknown rather than inventing zero values.
- Escape account label values according to Prometheus text exposition rules.

## Task List

### Phase 1: Metric contract

- [ ] Add tests defining account and server metric names, values, labels, omission rules, and escaping.
- [ ] Implement the minimal renderer to satisfy those tests.

### Phase 2: Exporter integration

- [ ] Connect the renderer and `WHMAPIClient` to `/metrics`.
- [ ] Add focused endpoint tests using an injected client/fixture without contacting WHM.

### Checkpoint: Stage 2 metrics

- [ ] Full local test suite passes.
- [ ] Python syntax validation passes.
- [ ] Existing UAPI helper code remains untouched except for endpoint integration.
- [ ] Manual WHM smoke test instructions are documented.

## Risks and Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Account metadata contains quotes or newlines | Invalid Prometheus output | Test and escape label values centrally. |
| Unlimited values are misreported as zero | Incorrect dashboards and alerts | Omit unknown optional metrics. |
| WHM command fails during scrape | Endpoint failure | Preserve the existing error boundary now; add last-good caching in a later stage. |
| Existing single-account behavior changes unexpectedly | Regression for current users | Leave existing UAPI helpers intact and cover the new contract independently. |

## Open Questions

- Review whether `/metrics` should later include both legacy UAPI metrics and WHM-wide metrics, or become WHM-only in the final architecture.
