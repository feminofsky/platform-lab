## Learned User Preferences

- Keep `feminofsky/platform-lab` public. Review staged diffs so kubeconfigs, Terraform state, private signing keys, OCI credentials, and tenancy identifiers never land in Git.

## Learned Workspace Facts

- On this Mac, Homebrew needs Xcode 27.2 selected at `/Applications/Xcode.app`. The Command Line Tools package has no macOS 27 SDK, and `xcode-select` must not stay pointed at the older Xcode under `~/Downloads`.
- The lab Docker context is the Colima VM `platform-lab` (`DOCKER_CONTEXT=colima-platform-lab`). Docker Desktop can own host port 5001, so a request to `127.0.0.1:5001` can miss `platform-lab-registry` and return 404 after a successful push. Kind nodes pull `localhost:5001` through containerd `hosts.toml` aimed at `platform-lab-registry:5000`.
- kind is the local twin of Oracle Kubernetes Engine. Shared workload charts must not contain localhost, Docker networks, Cilium, or OCI identifiers. `docs/adr/platform/0002-kind-is-the-local-twin-of-oke.md` and root `docs/adr/0002-provision-kind-with-opentofu.md` are different decisions; do not renumber either one.
- Cilium 1.20.5 is the only CNI. kindnet is disabled, kube-proxy stays, and Argo CD does not install Cilium because nodes stay NotReady until the CNI is up. Portable rules use Kubernetes NetworkPolicy. Argo CD Application `cilium-policies` syncs standing rules from `policies/cilium/`. The HTTP check fixture lives in `tests/cilium/` and is applied by `make net-policy`, because those namespaces exist only for the check. Workload charts do not mention Cilium. Changing the CNI replaces the cluster.
- Argo CD is loopback-only. `make argocd-ui` forwards to 127.0.0.1:9090 because 8080 is often held by an Infisical tunnel. The initial admin password lives only in the cluster secret and changes when Argo CD is reinstalled.
