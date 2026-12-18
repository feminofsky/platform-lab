# Request a research namespace

Use **Actions → Research environments → Run workflow** on main. Select Team A or Team B, enter a short name such as `genomics`, a public-safe cost code such as `research-42`, and a duration of 1–30 days. The default is seven days. The repository is public. Keep project secrets, personal data and confidential research names out of the inputs.

Preview is selected by default. Review the two manifests in the run summary. To propose the change, rerun with preview cleared, then follow the comparison link to open the PR. Only the branch job has write permission. A platform owner should check team membership, quotas, cost code, expiry and any existing cluster namespace with the same name. Form choices do not authenticate team membership.

## Review the result

Team A gets `team-a-env-genomics` and one destination on `team-a-services`. Argo CD tracks platform main. The existing Kyverno team baseline grants `team-a-devs` namespace-scoped view access and generates the following settings.

| Resource | Setting |
| --- | --- |
| Network | Deny ingress and egress by default, allow DNS to kube-dns |
| Total requests | 2 CPU and 4 GiB memory |
| Total limits | 4 CPU and 8 GiB memory |
| Pod quota | 10 |
| Container defaults | 50m CPU and 64 MiB requested, 500m CPU and 256 MiB limit |

After merge, check the root sync and all five generated resources before onboarding workloads. Confirm that only the owning team group can read Pods. Use the exact namespace in the GitOps catalog's application or service form after its namespace discovery change has merged.

```sh
kubectl --context kind-platform-lab -n team-a-env-genomics get networkpolicy,resourcequota,limitrange,rolebinding
kubectl --context kind-platform-lab -n team-a-env-genomics auth can-i get pods --as=lab-developer --as-group=team-a-devs
kubectl --context kind-platform-lab -n team-a-env-genomics auth can-i get pods --as=lab-developer --as-group=team-b-devs
```

## Renew or retire

Expiry starts at 00:00 UTC on the date shown. The daily 07:17 UTC workflow reports expired namespaces via a failed check. Expiry does not stop running Pods, revoke existing access or erase data. Renew with the same team and slug and a new horizon of up to 30 days from today. It must extend the existing date. The cost code stays fixed.

1. Review data retention, backups, persistent volumes, credentials and any unmanaged workloads. Remove catalog workloads by reviewed PR and wait for Argo CD to prune the Applications.
2. Use **retire** after expiry. The tool checks catalog main for remaining paths and removes the exact grant and namespace declaration from the proposed change. CI repeats the check. Recheck both repositories and live resources before merge to catch concurrent changes.
3. Review the root application's pending deletions in Argo CD. Confirm pruning only for the intended, empty namespace. Root sync can wait for this confirmation. Reverting before confirmation restores desired state. Recreating a deleted namespace does not recover its data.

## CLI

With Python 3.9+, PyYAML 6.0.3, Git and kubectl available, run from the repository root. Changes are previews unless `--write` is added. Open a PR with the two manifests for any changes. The report exits nonzero for expired environments.

```sh
python3 scripts/environments.py request --team team-a --slug genomics --cost-centre research-42 --days 7
python3 scripts/environments.py renew --team team-a --slug genomics --days 14
python3 scripts/environments.py report
python3 scripts/environments.py retire --team team-a --slug genomics
python3 scripts/pr-check.py
```
