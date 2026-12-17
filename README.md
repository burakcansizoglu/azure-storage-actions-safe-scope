# Azure Storage Actions: prove the scope before running the operation

A reversible six-blob lab. Local Python and Azure CLI orchestrate a managed Azure Storage Actions task, an account-scoped managed identity, mock evaluation and a separate real tag operation.

[Nextrazen walkthrough · How to scope an Azure Storage Actions task and verify which blobs changed](https://www.nextrazen.com/blog/azure-storage-actions-from-zero-tasks-assignments-and-safe-scope)

## Architecture and operating flow

![Lab architecture and verification boundaries](drawings/architecture-animated.webp)

[Static diagram](drawings/architecture-static.png) · [Animated SVG](drawings/architecture-animated.svg)

## Observed result

The observed mock and real runs each targeted five scoped objects and reported three simulated/real successful operations, with zero failed operations. Independent blob-tag checks verified that only the three intended objects changed. The orphaned assignment was subsequently recovered by recreating its empty parent account and deleting the completed assignment directly, then verifying reference removal before deleting the task/account/RG. Final lab resource and data-role checks passed. The corrected cleanup serializes terminal assignment deletion and verifies task-side references before deleting the task and account; its full replacement create-to-cleanup lifecycle has not been rerun.

## Reproduce

Read the [prerequisites, exact scope and cleanup instructions](code/README.md) before running.

```bash
export AZURE_SUBSCRIPTION_ID='<your-authorized-sandbox-subscription>'
export AZURE_LOCATION='northeurope'
python3 code/run_and_cleanup.py
```

The runner records its observations and ownership ledger under `verification/`. Use a disposable authorized lab environment and preserve the explicit cleanup boundary.

Original automation: MIT, copyright 2026 Burak Cansizoglu. Terraform is a separately validated alternative foundation; the recorded deployment used the Azure CLI runner.
