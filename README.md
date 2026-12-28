# Enterprise RAG Platform with End-to-End Evaluation and Assurance Pipeline

[![CI](https://github.com/oyeniffy/enterprise-rag-platform-evaluation-assurance/actions/workflows/ci.yml/badge.svg)](https://github.com/oyeniffy/enterprise-rag-platform-evaluation-assurance/actions/workflows/ci.yml)
[![Container](https://github.com/oyeniffy/enterprise-rag-platform-evaluation-assurance/actions/workflows/container.yml/badge.svg)](https://github.com/oyeniffy/enterprise-rag-platform-evaluation-assurance/actions/workflows/container.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

A retrieval-augmented generation (RAG) platform for regulated settings. It enforces document
access before it answers, cites its sources, declines when it has no evidence, and blocks a
change that makes it worse. It runs on a laptop with no cloud account, and has run on Azure
with AKS, Azure OpenAI and Azure AI Search.

**Contents:** [Why](#why) · [Capabilities](#capabilities) · [Architecture](#architecture) ·
[Assurance](#evaluation-and-assurance) · [Security](#security) · [Results](#results) ·
[Run it](#run-it) · [API](#api) · [Screenshots](#screenshots) · [Limits and roadmap](#limits-and-roadmap)

## Why

A RAG demo is easy to build and hard to trust. The questions that matter in an enterprise are
different: can a user see only what they may see, is each answer backed by evidence, will a
change that lowers quality be caught, and can a planted document turn the system against its
users? This project treats those as engineering requirements with tests and evidence.

## Capabilities

| Area | What is built |
|---|---|
| Ingestion | Upload, type checks, background parsing, chunking, embedding, indexing, versioning and deletion |
| Access control | Tenant and group filters inside the index, rechecked against document metadata |
| Grounding | Relevance floor, context budget, citation check, abstention, JSON and streaming answers |
| Injection defence | Question guardrails, screening of retrieved text, provider content filter handled as a refusal |
| Evaluation | Versioned golden set, deterministic checks, metrics and a report |
| Assurance | Approved baseline and policy that fail a pull request on regression |
| Azure | Terraform, Azure OpenAI, AI Search, Key Vault, AKS with workload identity |
| Operations | OpenTelemetry traces, metrics and logs, with a Grafana dashboard |

## Architecture

Core code depends on interfaces (ports). Adapters are chosen in one place, and a test fails
the build if the layers are crossed.

```mermaid
flowchart TB
  C[Client] --> API[FastAPI service]
  API --> S[Services: ingestion, retrieval, query]
  S --> P{{Ports}}
  P --> L[Local adapters: mock chat, hash embedder, in-memory index]
  P --> A[Azure adapters]
  A --> AOAI[Azure OpenAI: chat and embeddings]
  A --> SRCH[Azure AI Search]
  API -. OTLP .-> O[Prometheus, Tempo, Loki, Grafana]
```

### Ingestion

```mermaid
flowchart LR
  U[Upload] --> V[Validate type and size] --> Q[Job queue] --> W[Parse and chunk] --> E[Embed] --> I[Index with tenant and groups] --> K[Verify] --> PUB[Publish version]
```

A version is published only after the index is shown to hold every chunk.

### Query

```mermaid
sequenceDiagram
  participant U as User
  participant A as API
  participant I as Index
  participant M as Model
  U->>A: Question with token
  A->>A: Authenticate and check the question
  A->>I: Search, filtered by tenant and groups
  I-->>A: Candidate passages
  A->>A: Recheck access, rank, apply floor
  A->>A: Remove instruction-like sentences
  A->>M: Question and evidence
  M-->>A: Answer with citations
  A->>A: Check citations
  A-->>U: Answer, abstention or block
```

Details: [ingestion](docs/ingestion.md), [query pipeline](docs/query-pipeline.md),
[adding an adapter](docs/adding-an-adapter.md). The [design pack](docs/architecture/README.md)
describes a wider target architecture; not all of it is built.

## Evaluation and assurance

```mermaid
flowchart LR
  PR[Pull request] --> T[Tests on 3 Python versions] --> G
  PR --> D[Container demo and image scan] --> G
  PR --> EV[Evaluate golden set] --> POL[Compare with policy and baseline] --> G{All required checks pass?}
  G -->|yes| M[Merge allowed]
  G -->|no| B[Blocked]
```

- **Zero tolerance** for failures of the answer contract, retrieval visibility, citation
  validity or forbidden content.
- **Regression limit** of 0.02 against the approved baseline for retrieval, citation, answer
  and abstention metrics.
- **Launch targets** warn but do not block. **Missing evidence fails.**
- **Waivers** are named, approved and expire. Model-judged metrics are waived until a judge
  is calibrated.

See [evaluation](docs/evaluation.md) and [assurance gates](docs/assurance-gates.md).

## Security

- Azure services are called with **Microsoft Entra ID**; API keys are turned off on Azure
  OpenAI and AI Search.
- The AKS pod runs non-root, read-only, with no capabilities and no public endpoint.
- **Default-deny network policy**, enforced by Cilium and tested on a live cluster.
- Image scanning in CI, a pre-commit secret check, and GitHub secret push protection.

Roles, checks and gaps: [Zero Trust controls](docs/zero-trust.md).

## Results

| Result | Scope |
|---|---|
| 26 of 26 end-to-end checks on AKS | Azure chat, embeddings and AI Search, workload identity, one node |
| 22 of 22 answered, 11 of 11 refused | Azure chat, embeddings and AI Search, floor 0.30, 33 cases |
| Gate **fails** on the Azure configuration | Context precision 0.56 against a mock-model baseline of 0.68 |

**What the real model taught.** One planted instruction in a test document made the provider's
content filter block three questions, two of them legitimate. The mock never showed it.
Screening retrieved text removed the block. It also showed that a word-counting reranker was
discarding the right passage, which ranking by search score fixed at the cost of precision.

Every result is dated and recorded in the [evidence log](docs/evidence/README.md).

## Run it

### Locally

Needs Docker, Git and Python 3.11 or newer. In Git Bash or a Unix shell:

```bash
git clone https://github.com/oyeniffy/enterprise-rag-platform-evaluation-assurance.git
cd enterprise-rag-platform-evaluation-assurance
cp .env.example .env    # put a random value of 32+ characters after the =
docker compose -f docker-compose.yml -f compose.observability.yaml up -d --build --wait
bash scripts/demo.sh    # end-to-end checks
```

Grafana is at http://localhost:3000. See the [quickstart](docs/quickstart.md) and
[verify](docs/verify.md).

### On Azure

These create resources in your subscription; some bill by the hour. Destroy them afterwards.

1. State storage and base environment: [Azure foundation](docs/azure-foundation.md).
2. Short-lived AKS demo: `infra/azure/aks`, `scripts/aks_deploy.sh`,
   `scripts/aks_verify_network.sh`.

| Setting | Values (default first) |
|---|---|
| `RAG_CHAT_PROVIDER` | `mock`, `azure-openai` |
| `RAG_EMBEDDING_PROVIDER` | `hash`, `azure-openai` |
| `RAG_INDEX_PROVIDER` | `memory`, `azure-search` |
| `RAG_QUERY_RERANKER` | `lexical`, `retrieval` |
| `RAG_AZURE_OPENAI_ENDPOINT`, `RAG_AZURE_SEARCH_ENDPOINT` | Service addresses |
| `RAG_OTLP_ENDPOINT` | Empty (off), or a collector address |

## API

| Method and path | Purpose |
|---|---|
| `POST /v1/documents` | Upload a document |
| `GET /v1/documents/{id}` | Document status |
| `GET /v1/documents/{id}/versions/{version_id}` | Version status |
| `DELETE /v1/documents/{id}` | Delete a document |
| `POST /v1/search` | Access-filtered search |
| `POST /v1/query` | Cited answer |
| `POST /v1/query/stream` | Streamed answer |
| `GET /v1/whoami` | Who the token says you are |
| `GET /healthz`, `GET /readyz` | Health |

## Repository layout

```text
src/rag_platform/   domain, ports, services, adapters, api, evaluation
eval/               golden set, gate policy and approved baseline
infra/azure/        Terraform: dev and aks
deploy/             Kubernetes and dashboard files
scripts/            demo, AKS deploy and network checks
docs/               guides, design pack, evidence and screenshots
tests/              unit, contract, service, API and architecture tests
```

**Stack:** Python, FastAPI, Pydantic, pytest, mypy, Ruff, Docker, GitHub Actions, Terraform,
Kubernetes, Cilium, Azure OpenAI, Azure AI Search, OpenTelemetry, Grafana.

## Screenshots

End-to-end demo on AKS:

![26 of 26 checks passing on AKS](docs/screenshots/aks-demo-26-of-26.png)

Dashboard during a local run with the mock model:

![Grafana dashboard](docs/screenshots/observability-dashboard.png)

Network policy enforced on AKS:

![Network policy test results](docs/screenshots/aks-network-policy-enforced.png)

More, grouped. Click to open. Earlier pictures show the project as it was at that time.

<details>
<summary><b>Assurance gate and CI</b></summary>

**Gate passing**

![Gate passing](docs/screenshots/ci-gate-pass.png)

**Gate failing a bad change**

![Gate failing a bad change](docs/screenshots/ci-gate-fail.png)

**The bad pull request could not be merged**

![The bad pull request could not be merged](docs/screenshots/gate-blocked-pr-checks.png)

**Required checks on main**

![Required checks on main](docs/screenshots/branch-protection-required-checks.png)

**Query pipeline pull request checks**

![Query pipeline pull request checks](docs/screenshots/pr30-checks-green.png)

**Evaluation pull request checks**

![Evaluation pull request checks](docs/screenshots/pr32-checks-green.png)

</details>

<details>
<summary><b>Evaluation in CI</b></summary>

**Run details**

![Run details](docs/screenshots/eval-ci-run-details.png)

**Metrics summary**

![Metrics summary](docs/screenshots/eval-ci-metrics-summary.png)

**Metrics after the relevance floor change**

![Metrics after the relevance floor change](docs/screenshots/eval-ci-metrics-after-floor.png)

**Report kept as an artifact**

![Report kept as an artifact](docs/screenshots/eval-ci-artifact.png)

</details>

<details>
<summary><b>Real Azure models</b></summary>

**Before: one planted instruction blocked three questions**

![Before: one planted instruction blocked three questions](docs/screenshots/real-model-poisoned-document-before.png)

**After screening retrieved text**

![After screening retrieved text](docs/screenshots/real-model-poisoned-document-after.png)

**Run with Azure AI Search**

![Run with Azure AI Search](docs/screenshots/ai-search-evaluation.png)

**The app on AKS using AI Search**

![The app on AKS using AI Search](docs/screenshots/aks-ai-search-26-of-26.png)

</details>

<details>
<summary><b>Azure infrastructure</b></summary>

**Terraform destroy**

![Terraform destroy](docs/screenshots/terraform-destroy-foundation.png)

**Rebuilt from code, no drift**

![Rebuilt from code, no drift](docs/screenshots/terraform-foundation-state.png)

**AKS node and pod**

![AKS node and pod](docs/screenshots/aks-cluster-running.png)

</details>

<details>
<summary><b>Delivery history</b></summary>

**Project board at the start**

![Project board at the start](docs/screenshots/01-project-board.png)

**First CI runs**

![First CI runs](docs/screenshots/02-ci-passing.png)

**Architecture documents**

![Architecture documents](docs/screenshots/03-architecture-docs.png)

**Demo transcript in Docker**

![Demo transcript in Docker](docs/screenshots/demo-26-of-26-transcript.png)

**Board after the evaluation pipeline**

![Board after the evaluation pipeline](docs/screenshots/board-after-evaluation.png)

</details>

## Limits and roadmap

| Limit today | Next step |
|---|---|
| Metadata and queue are in memory, so one replica | Durable database and queue |
| Development tokens, not user sign-in | Microsoft Entra ID authentication |
| Context precision below the baseline on Azure | Better reranking and a larger golden set |
| No model judge | Human-labelled set and judge calibration |
| AI Search: public endpoint, vector search plus word overlap in the app | Private endpoint and hybrid ranking on a paid tier |

## Development

```bash
python -m venv .venv
source .venv/bin/activate        # Windows Git Bash: source .venv/Scripts/activate
pip install -e ".[dev]"
pre-commit install
pytest
```

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).
