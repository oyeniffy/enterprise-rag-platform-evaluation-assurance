# Zero Trust and security controls

What is enforced, how it was checked, and what it does not cover.

## Identities and roles

| Identity | Role | Scope | Why |
|---|---|---|---|
| Application (workload identity) | Cognitive Services OpenAI User | The Azure OpenAI account | Call the models, nothing else |
| Developer running evaluations | Search Service and Search Index Data Contributor | The AI Search service | Create the index and use it |
| Application (workload identity) | Search Service and Search Index Data Contributor | The AI Search service | Create the index and use it |
| AKS kubelet | AcrPull | The container registry | Pull the image |
| Developer running evaluations | Cognitive Services OpenAI User | The Azure OpenAI account | Run real-model tests with their own sign-in |

Azure OpenAI has API keys turned off (`local_auth_enabled = false`), so there is no model
key to store or leak. The registry's admin account is turned off.

AI Search also has API keys turned off (`local_authentication_enabled = false`). The free tier
has no private endpoint. On AKS the application's workload identity holds both search roles on this one service,
because it creates its own index.

## Workload

The pod runs as a non-root user with a read-only root filesystem, no Linux capabilities, no
privilege escalation and the default seccomp profile, in a namespace that enforces the
`restricted` pod security standard. It has no public endpoint.

## Network

Cilium enforces the rules on AKS.

- All traffic in the namespace is denied by default (`deploy/aks/network-policy.yaml`).
- The app may resolve DNS and make HTTPS calls to public addresses.
- The Kubernetes API server is denied by name (`deploy/aks/deny-apiserver.yaml`).

`bash scripts/aks_verify_network.sh` tests this on a running cluster. The first run failed:
the API server was still reachable through the public HTTPS rule. The explicit deny fixed it
([evidence](screenshots/aks-network-policy-enforced.png)).

## Supply chain and secrets

- The container image is scanned in CI with Grype. A high or critical flaw that has a fix
  available fails the build. The scanner action is pinned to a commit.
- A secret check runs before each commit and in CI. GitHub secret scanning and push
  protection are on for the repository.

## Not covered

- The app can still reach any public HTTPS host. Limiting by host name needs an egress
  firewall or host-aware policies.
- The API accepts development tokens signed with a shared secret, not Microsoft Entra ID.
- The AKS API server is public and local cluster accounts are enabled.
- Key Vault is provisioned but the application does not read from it yet.
- The image scan ignores flaws with no fix and those below high severity.
- Most GitHub Actions are referenced by version tag, not by commit.
- Screening of retrieved text for planted instructions uses patterns, which rewording can
  get past.
