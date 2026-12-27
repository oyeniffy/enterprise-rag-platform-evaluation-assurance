# Enterprise RAG Platform with End-to-End Evaluation and Assurance Pipeline

[![CI](https://github.com/oyeniffy/enterprise-rag-platform-evaluation-assurance/actions/workflows/ci.yml/badge.svg)](https://github.com/oyeniffy/enterprise-rag-platform-evaluation-assurance/actions/workflows/ci.yml)
[![Container](https://github.com/oyeniffy/enterprise-rag-platform-evaluation-assurance/actions/workflows/container.yml/badge.svg)](https://github.com/oyeniffy/enterprise-rag-platform-evaluation-assurance/actions/workflows/container.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

A retrieval-augmented generation (RAG) service that enforces document access before it
answers, cites its sources, declines when it has no evidence, and blocks a change that makes
it worse. It runs on a laptop with no cloud account, and has been run on Azure Kubernetes
Service (AKS) with Azure OpenAI.

## What it does

- **Access control at retrieval.** A user only gets passages from documents their tenant and
  groups allow.
- **Grounded answers.** Answers carry citations that are checked against the evidence sent to
  the model. Otherwise the answer is withheld.
- **Injection defences.** Suspicious questions are blocked, and instruction-like sentences are
  removed from retrieved text before the model sees it.
- **Release gate.** Every pull request is evaluated against an approved baseline.
- **Zero Trust.** Workload identity instead of model API keys, default-deny network policy and
  image scanning.
- **Observability.** OpenTelemetry traces, metrics and logs without question or document text.

## Architecture (as built)

```mermaid
flowchart LR
  U[Client with token] --> API[FastAPI service]
  API --> ING[Ingestion worker]
  ING --> EMB[Embedder]
  ING --> IDX[(Index and metadata, in memory)]
  API --> RET[Retrieve with tenant and group filter]
  RET --> IDX
  RET --> RR[Rerank and relevance floor]
  RR --> SCR[Screen evidence]
  SCR --> LLM[Chat model]
  LLM --> CIT[Citation check]
  CIT --> U
  EMB -. Azure profile .-> AOAI[Azure OpenAI via Entra ID]
  LLM -.-> AOAI
  API -. OTLP .-> OBS[Grafana, Prometheus, Tempo, Loki]
  EVAL[Evaluation and gate in CI] --> RET
```

Chat and embedding models sit behind interfaces: deterministic stand-ins by default, Azure
OpenAI when configured. The [design pack](docs/architecture/README.md) describes the wider
target architecture, including parts that are **not built yet**.

## Run it locally

Needs Docker, Git and Python 3.11 or newer. In Git Bash or a Unix shell:

```bash
git clone https://github.com/oyeniffy/enterprise-rag-platform-evaluation-assurance.git
cd enterprise-rag-platform-evaluation-assurance
cp .env.example .env    # put a random value of 32+ characters after the =
docker compose -f docker-compose.yml -f compose.observability.yaml up -d --build --wait
bash scripts/demo.sh    # end-to-end checks
```

Grafana is at http://localhost:3000. More options are in the [quickstart](docs/quickstart.md),
and [verify](docs/verify.md) shows how to check the claims yourself.

## Run it on Azure

[Azure foundation](docs/azure-foundation.md) covers the Terraform. The short-lived AKS demo is
in `infra/azure/aks`, `scripts/aks_deploy.sh` and `scripts/aks_verify_network.sh`. These
create billable resources: destroy them when you finish.

## Evidence

Dated records with the real output are in the [evidence log](docs/evidence/README.md).

| Result | Scope |
|---|---|
| 26 of 26 end-to-end checks passed on AKS | Azure chat and embedding models, one node, destroyed afterwards |
| 22 of 22 questions answered and 11 of 11 refused | Azure models, search-score ranking, floor 0.30, 33 cases only |
| Gate **fails** on that configuration | Context precision 0.56 against a mock-model baseline of 0.68 |

**A finding worth reading.** One planted instruction in a test document made the model
provider's content filter block three questions, two of them legitimate. The mock model never
showed it. Screening retrieved text fixed the block
([before](docs/screenshots/real-model-poisoned-document-before.png),
[after](docs/screenshots/real-model-poisoned-document-after.png)).

### Screenshots

End-to-end demo on AKS:

![26 of 26 checks passing on AKS](docs/screenshots/aks-demo-26-of-26.png)

Dashboard during a local run with the mock model:

![Grafana dashboard](docs/screenshots/observability-dashboard.png)

A deliberately bad change blocked by the gate:

![Pull request blocked by failing checks](docs/screenshots/gate-blocked-pr-checks.png)

Network policy enforced on AKS:

![Network policy test results](docs/screenshots/aks-network-policy-enforced.png)

## Limits

- The index, metadata and queue are held in memory, so there is one replica and data is lost on
  restart.
- The API uses development tokens, not Microsoft Entra ID sign-in.
- CI evaluates with the mock model; real-model runs are manual.
- The golden set is small, and no model judge scores answer quality yet.
- Security gaps are listed in [Zero Trust controls](docs/zero-trust.md#not-covered).

## Documentation

[Ingestion](docs/ingestion.md) ·
[Query pipeline](docs/query-pipeline.md) ·
[Evaluation](docs/evaluation.md) ·
[Assurance gates](docs/assurance-gates.md) ·
[Zero Trust](docs/zero-trust.md) ·
[Adding an adapter](docs/adding-an-adapter.md)

## Development

```bash
python -m venv .venv
source .venv/bin/activate        # Windows Git Bash: source .venv/Scripts/activate
pip install -e ".[dev]"
pre-commit install
pytest
```

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).
