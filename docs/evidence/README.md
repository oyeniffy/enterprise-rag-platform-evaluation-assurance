# Evidence log

Dated records that the project does what it says. Each entry names the code it came from, what
was run, and the real output. Entries are added as the project grows and are never edited
afterwards; a newer entry supersedes an older one.

| Date | Entry | What it shows |
|---|---|---|
| 2026-12-15 | [Ingestion run in Docker](2026-12-15-docker-ingestion-run.md) | Upload, background publishing, search, access control and deletion in a real container |
| 2026-12-17 | [Demo transcript](demo-20261217-095529.txt) | 18 of 18 end-to-end checks passed in a real container |
| 2026-12-19 | [Demo transcript](demo-20261219-220737.txt) | 26 of 26 end-to-end checks passed in a real container, now including grounded answers, abstention, injection blocking and streaming |
| 2026-12-19 | [CI result](../screenshots/pr30-checks-green.png) and [demo list](../screenshots/demo-26-of-26-transcript.png) | Screenshots of the merged query pipeline PR with all 5 checks passing, and the 26-check demo transcript |
| 2026-12-20 | [Run details](../screenshots/eval-ci-run-details.png), [metrics](../screenshots/eval-ci-metrics-summary.png), [artifact](../screenshots/eval-ci-artifact.png) and [checks](../screenshots/pr32-checks-green.png) | The evaluation pipeline running in CI on a fresh machine: 33 cases, the report on the run summary, the report kept as a downloadable artifact, and all 6 checks passing. Figures are from the local mock model and show the machinery works, not answer quality. See [evaluation](../evaluation.md) |
| 2026-12-20 | [Project board](../screenshots/board-after-evaluation.png) | The project board after the evaluation pipeline merged: the query pipeline (#7), ingestion (#8) and evaluation (#9) issues are Done with their linked pull requests, and assurance gates (#10) and the Azure work are still Todo |
| 2026-12-21 | [Relevance floor sweep](2026-12-21-relevance-floor-sweep.md) | Eight runs of the evaluation at different relevance floors, and why 0.30 replaces 0.15: all 20 real questions still answered, 9 of 11 refusals correct (was 6), context precision 0.68 (was 0.45), no leaks at any setting |
| 2026-12-22 | [Gate passing](../screenshots/ci-gate-pass.png), [required checks](../screenshots/branch-protection-required-checks.png), [blocked pull request](../screenshots/gate-blocked-pr-checks.png) and [failing gate](../screenshots/ci-gate-fail.png) | The assurance gate in CI. A passing run, the six checks required on main, and a deliberately bad change (a relevance filter that refuses most questions) that failed three regression rules and could not be merged. The pull request was closed unmerged. See [assurance gates](../assurance-gates.md) |
| 2026-12-24 | [Destroy](../screenshots/terraform-destroy-foundation.png) and [rebuilt state](../screenshots/terraform-foundation-state.png) | The Terraform foundation: all 5 resources destroyed on one subscription, then applied from the same code to a new one, where the plan shows no changes. See [Azure foundation](../azure-foundation.md) |

Screenshots of the project board, CI and architecture pages are in
[../screenshots](../screenshots). Transcripts written by `bash scripts/demo.sh --save` land in
this folder as `demo-<date>-<time>.txt`.
