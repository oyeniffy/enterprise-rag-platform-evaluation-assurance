# Verify that it works

You do not have to take anyone's word for it. There are four ways to check, from two minutes
with no setup to a full deployment in your own Azure subscription.

| Level | What you do | Time | Needs |
|---|---|---|---|
| 1. Look | Read the CI results, the architecture and the evidence log | 2 min | A browser |
| 2. Run the demo | Start the container and run one script that prints a PASS/FAIL checklist | 5 min | Docker, Python |
| 3. Run the tests | Run every test, including the contract tests any new adapter must pass | 10 min | Python |
| 4. Deploy it | Run the preflight check, apply the Terraform into your own subscription, run the same demo against it, then destroy it | 1 hour | An Azure subscription |

Level 4 arrives with the Azure milestone.

## Level 1: look

- The **CI** and **Container** badges on the README show whether the tests pass and whether the
  built container passes the end-to-end demo on every change.
- [docs/architecture](architecture/README.md) holds the system design, ten diagrams and twelve
  decision records.
- [docs/evidence](evidence/README.md) holds dated run transcripts and screenshots, each tied to
  the commit it came from.

## Level 2: run the demo

```bash
git clone https://github.com/oyeniffy/enterprise-rag-platform-evaluation-assurance.git
cd enterprise-rag-platform-evaluation-assurance
python -m venv .venv && source .venv/bin/activate     # Windows Git Bash: .venv/Scripts/activate
pip install -e .
python -c "import secrets; print('RAG_SECRET_DEV_TOKEN_SECRET=' + secrets.token_urlsafe(48))" > .env
docker compose up --build -d --wait
bash scripts/demo.sh
docker compose down
```

The script uploads a document, waits for it to be published, searches it as different people,
asks it questions and checks every answer is cited, tries to break the rules, updates and deletes it, and prints:

```
Access control
  PASS  a member of the allowed group finds the document
  PASS  someone outside the group finds nothing
  PASS  someone without the owner role cannot upload (403)
  ...
26 of 26 checks passed
```

A failing check prints `FAIL` and the script exits with code 1, so you can use it in your own
pipeline. `bash scripts/demo.sh --save` also writes a transcript to `docs/evidence/`.

## Level 3: run the tests

```bash
pip install -e ".[dev]"
ruff check . && ruff format --check . && mypy && pytest
```

About 340 tests run in a few seconds, with no network and no cloud account. The contract tests
in `tests/contracts/` are the important ones: they define what every adapter must do, such as
never returning another tenant's data. See [adding an adapter](adding-an-adapter.md).

## What is real today, and what is a stand-in

| Part | Today | Planned |
|---|---|---|
| Authentication | Signed development tokens | Microsoft Entra ID |
| Chat model | Deterministic mock | Azure OpenAI |
| Embeddings | Hashing embedder (lexical similarity) | Azure OpenAI embeddings |
| Search index | In memory | Azure AI Search |
| Metadata | In memory | PostgreSQL |
| Work queue | In memory | Azure Service Bus |
| Original files | Local disk | Azure Blob Storage |

**Real now:** the API and its error handling, access control, the ingestion pipeline and its
state machine, retries and dead-lettering, input validation, deletion, the query pipeline
(see [the query pipeline](query-pipeline.md)), the evaluation pipeline on a 33-case golden set
(see [evaluation](evaluation.md)), the assurance gate that fails a build on a safety failure or a regression (see [assurance gates](assurance-gates.md)), the hardened container, the tests and the CI.

**Not proven yet:** answer quality. The stand-in model and embedder prove the wiring and the
security behaviour, not how good the answers are. The first evaluation run found a lenient relevance threshold
(context precision 0.45 against a 0.75 target) and no leaks. The citation check proves a citation points at a passage the
model was given, not that the passage supports the claim. That evidence comes from the evaluation
pipeline and the Azure deployment, and will appear in the evidence log when it exists.

## Found a problem?

Open an issue with the command you ran and its output. For a security problem, use the private
**Report a vulnerability** form on the repository's Security tab.
