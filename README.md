# Azure Storage Actions: prove the scope before running the operation

A reversible six-blob lab. Local Python and Azure CLI orchestrate a managed Azure Storage Actions task, an account-scoped managed identity, mock evaluation and a separate real tag operation.

## Architecture and operating flow

![Lab architecture and verification boundaries](drawings/architecture-animated.webp)

[Static diagram](drawings/architecture-static.png) · [Animated SVG](drawings/architecture-animated.svg)

## Observed result

The observed mock and real runs each targeted five scoped objects and reported three simulated/real successful operations, with zero failed operations. Independent blob-tag checks verified that only the three intended objects changed. The recorded cleanup remains open: one task retains a stale assignment reference after its account was deleted. Both deletion and a documented enabled-only PATCH were rejected. The corrected cleanup waits for task-side references to disappear and deletes the task before the account; that full replacement lifecycle has not been rerun.

## Reproduce

Read the [prerequisites, exact scope and cleanup instructions](code/README.md) before running.

```bash
export AZURE_SUBSCRIPTION_ID='<your-authorized-sandbox-subscription>'
export AZURE_LOCATION='northeurope'
python3 code/run_and_cleanup.py
```

The runner records its observations and ownership ledger under `verification/`. Use a disposable authorized lab environment and preserve the explicit cleanup boundary.

Original automation: MIT, copyright 2026 Burak Cansizoglu. Terraform is a separately validated alternative foundation; the recorded deployment used the Azure CLI runner.
