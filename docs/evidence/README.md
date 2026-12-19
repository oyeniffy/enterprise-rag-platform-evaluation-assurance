# Evidence log

Dated records that the project does what it says. Each entry names the code it came from, what
was run, and the real output. Entries are added as the project grows and are never edited
afterwards; a newer entry supersedes an older one.

| Date | Entry | What it shows |
|---|---|---|
| 2026-12-15 | [Ingestion run in Docker](2026-12-15-docker-ingestion-run.md) | Upload, background publishing, search, access control and deletion in a real container |
| 2026-12-17 | [Demo transcript](demo-20261217-095529.txt) | 18 of 18 end-to-end checks passed in a real container |
| 2026-12-19 | [Demo transcript](demo-20261219-220737.txt) | 26 of 26 end-to-end checks passed in a real container, now including grounded answers, abstention, injection blocking and streaming |

Screenshots of the project board, CI and architecture pages are in
[../screenshots](../screenshots). Transcripts written by `bash scripts/demo.sh --save` land in
this folder as `demo-<date>-<time>.txt`.
