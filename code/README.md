# Azure Storage Actions: a scoped, reversible first lab

This lab models an engineering team classifying JSON export files before a downstream retention workflow. It deliberately **adds tags**, rather than deleting objects or applying an immutable policy.

The recorded execution uses `run_lab.py` and the installed Azure CLI. The Terraform directory is an **alternative foundation**, validated separately; it was not the deployment engine for the recorded run. Do not mix the two ownership models in one resource group.

## Prerequisites

- Azure CLI signed in to the intended sandbox subscription. Authenticate locally; never put tokens, SAS, storage keys or a connection string into this repository.
- Python 3.11+ and permission to create/delete a dedicated resource group, register the two providers when necessary, and assign data roles only within the new account.
- An eligible region supported by both Azure Storage and Storage Actions. The task and account must be in the same region. Provider availability does not guarantee that a subscription can create an account in every listed region.
- Trusted Azure services access enabled explicitly (`AzureServices` bypass), as required by the assignment documentation. This small lab retains the public network endpoint and default action Allow; it does not demonstrate a private-endpoint or restricted-firewall design.
- The implementation uses Storage Actions Blob Data Operator inside the owned lab account. It authorizes more than the single tag operation shown here. Review operation-specific permissions for production rather than granting that role across a subscription.
- The target is six synthetic blobs, one LRS StorageV2 account, one task and two one-time assignments. Mock runs still scan and are billed; this is a small validation fixture, not a free or large-scale benchmark.

## Recorded test contract

| Fixture | Case-sensitive `.json` condition | Assignment scope | Expected real-run change |
|---|---|---|---|
| `alpha.json` | Match | Included | Add `review=canary` |
| `beta.json` | Match | Included | Add `review=canary` |
| `gamma.JSON` | No match | Included | None |
| `notes.txt` | No match | Included | None |
| `folder/delta.json` | Match | Included | Add `review=canary` |
| `excluded/skip.json` | Match | Excluded prefix | None |

Every blob begins with `stage=raw`. `SetBlobTags` supplies the complete intended tag set (`stage=raw`, `review=canary`); it is not presented as a general merge operation.

The task predicate is:

```text
[[and(equals(Container.Name, 'fixtures'), endsWith_cs(Name, '.json'))]]
```

The assignment narrows enumeration to `fixtures/` and excludes `fixtures/excluded/`. The report container is separate. Both selection layers are part of the proof.

## Run with Azure CLI and Python

From a checkout retaining the `code/` directory beneath its lab folder:

```bash
git clone https://github.com/burakcansizoglu/azure-storage-actions-safe-scope.git
cd azure-storage-actions-safe-scope
# Checkout the commit linked by the article for the recorded implementation.

export AZURE_SUBSCRIPTION_ID='<your-sandbox-subscription-id>'
export AZURE_LOCATION='northeurope'  # select an eligible supported region

python3 code/run_and_cleanup.py
ansible-playbook -i localhost, code/verify.yml
```

The wrapper starts from zero: deploy a NEW lab, verify the actual mock, verify the real one-time run, and enter cleanup in `finally`. It cleans only when this invocation created or changed the owned ledger. Refusing a duplicate deployment leaves an unchanged existing ledger and its running resources alone. A new partial deployment still enters cleanup.

Assignment deletes are serialized and followed to terminal completion. Cleanup then waits for task-side references to disappear, deletes and verifies the task, and only afterwards deletes the account/resource group. Any remaining reference or unverified teardown causes failure, preserving the resources needed for safe reconciliation. The success report is generated only after execution and verified cleanup pass.

Help is offline and does not initialize a lab:

```bash
python3 code/run_and_cleanup.py --help
```

The script writes raw, timestamped API observations to `verification/`, including request bodies, assignment reports, before/after tags, operation durations, the ownership ledger and cleanup receipts. Those records can contain tenant/resource identifiers; review and sanitize them before publishing. The bearer token used to identify the current caller is read only in memory and is never logged or written.

## Alternative Terraform foundation

This option creates the account, task, task identity and task-scoped role assignment. It intentionally does not seed fixtures or enable a scheduled assignment.

The provider explicitly uses Azure AD for Storage APIs because shared-key access is disabled. See the [AzureRM authentication setting](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs#storage_use_azuread); ensure the applying principal has the required access.

```bash
az provider register --namespace Microsoft.Storage --subscription "$AZURE_SUBSCRIPTION_ID"
az provider register --namespace Microsoft.StorageActions --subscription "$AZURE_SUBSCRIPTION_ID"

terraform -chdir=code/terraform init
terraform -chdir=code/terraform plan \
  -var="subscription_id=$AZURE_SUBSCRIPTION_ID" \
  -var="location=$AZURE_LOCATION"
terraform -chdir=code/terraform apply \
  -var="subscription_id=$AZURE_SUBSCRIPTION_ID" \
  -var="location=$AZURE_LOCATION"
# Before leaving the lab:
terraform -chdir=code/terraform destroy \
  -var="subscription_id=$AZURE_SUBSCRIPTION_ID" \
  -var="location=$AZURE_LOCATION"
```

Registration is subscription configuration, not part of Terraform's resource group. Record the original state. Restore it only after confirming no other workload now uses that provider; never unregister a shared provider as a generic cleanup command.

## Boundaries

- Mock evaluation demonstrates target selection without mutation; it does not prove that the later mutation will have permission to succeed.
- A task definition is shared configuration. Reusing it for additional assignments expands the rollout surface.
- Roles are scoped to one disposable account; the predicate itself is not a security sandbox.
- Six fixtures establish a correctness example. They do not measure throughput, failure tolerance at scale, or a customer outcome.
- No client records, irreversible immutability rules, production data or recurring schedule belong in this lab.

## Recorded execution and current limitation

Actual MockRun and RunOnce service reports both succeeded: five objects in scope, three matching/simulated or operated objects, zero failures. Independent reads proved that the mock changed no tags and that only the three intended blobs changed during the real run.

The original teardown began RG deletion before asynchronous assignment reference updates completed, leaving an orphan after the account disappeared. This was recovered by recreating the same empty account and directly deleting its completed assignment using the documented API, without changing its trigger, adding data roles, uploading fixtures or requesting a run. After terminal deletion and empty task-side references were verified, the task, account and RG were deleted. Final owned-resource and lab-data-role checks passed. Administrative Owner access was preserved. No final-cost or production claim is made.

The corrected cleanup serializes terminal deletes and requires empty task-side references plus task absence before account/RG deletion. The recovery exercised these terminal deletion/dependency checks against the existing lab. The complete revised cloud sequence has not been rerun from a fresh deployment. Offline wrapper/preflight tests use stubs and check ownership/failure behavior; the Ansible verifier checks the original service/tag observations and final cleanup receipt.

```bash
python3 -m unittest discover -s code/tests -v
```

## Sources

- [Create a storage task](https://learn.microsoft.com/en-us/azure/storage-actions/storage-tasks/storage-task-create)
- [Storage task conditions and case-sensitive operators](https://learn.microsoft.com/en-us/azure/storage-actions/storage-tasks/storage-task-conditions)
- [Task operation format](https://learn.microsoft.com/en-us/azure/storage-actions/storage-tasks/storage-task-operations)
- [Mock-run semantics and billing](https://learn.microsoft.com/en-us/azure/storage-actions/storage-tasks/storage-task-mock-run)
- [Task REST API, 2023-01-01](https://learn.microsoft.com/en-us/rest/api/storageactions/storage-tasks/create?view=rest-storageactions-2023-01-01)
- [Assignment REST API, 2026-04-01](https://learn.microsoft.com/en-us/rest/api/storagerp/storage-task-assignments/create?view=rest-storagerp-2026-04-01)
