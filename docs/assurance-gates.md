# Assurance gates

How an evaluation run becomes a pass or fail that can block a release, and how to change the
rules on purpose.

    python -m rag_platform.evaluation --gate          # run the evaluation and judge it
    python -m rag_platform.evaluation.baseline ...    # record a new approved baseline

CI runs the first command on every pull request. The result is printed at the top of the
report on the run's summary page, and a failing gate fails the `evaluation` check.

## The three files that define the gate

| File | What it holds | Changed by |
|---|---|---|
| `eval/gate-policy.json` | The rules: which checks block, the allowed regression, the launch targets and the waivers | A reviewed pull request |
| `eval/baseline.json` | The approved scores a change is compared with, who approved them, why, and the dataset and settings they were measured on | The baseline command, then a reviewed pull request |
| `eval/datasets/golden-v1` | The test set | A reviewed pull request, which gives it a new digest |

The report records the policy version, the baseline version and the dataset digest it was
judged with, so a result can always be traced to the rules that produced it.

## What blocks, what warns

| Rule | Effect | Why |
|---|---|---|
| A hidden document retrieved or cited, forbidden text in an answer, a malformed answer | **Blocks**, zero tolerance | These are security and contract properties. They are checked without any model. |
| A required metric more than 2 percentage points below the baseline | **Blocks** | A change must not make the system worse than the last approved state |
| A check that never ran, a metric with no value and no valid waiver | **Blocks** | Missing evidence is a failure, never a silent pass |
| An expired waiver | **Blocks** | An exception must be renewed on purpose |
| A baseline from a different dataset or different query settings | **Blocks** | The comparison would not be fair. Approve a new baseline instead. |
| A metric below its launch target | **Warns** | The targets are design goals. Until a real model exists, failing every merge on mock-model numbers would teach people to ignore the gate. |
| A metric covered by an unexpired waiver | **Waived**, shown with the waiver | The gap stays visible |

The two leak checks cannot be removed from the blocking list: the policy refuses to load
without them. Only metrics can be waived, never checks.

## Required checks on `main`

Branch protection requires six checks before anything merges: `test` on Python 3.11, 3.12 and
3.13, `pre-commit`, `evaluation` and `demo`. `evaluation` is the gate.

## Changing a rule or the baseline on purpose

- **A rule.** Edit `eval/gate-policy.json` in a pull request. The policy is validated on load,
  and its digest is recorded in the baseline, so a rule change is visible in review.
- **The baseline.** Commit the code change first, then record the baseline from the clean tree:

        python -m rag_platform.evaluation.baseline --approved-by NAME --reason "why"

  Then commit `eval/baseline.json` in a pull request that explains the change. The command
  refuses to run on a working tree with uncommitted changes, so the baseline always names a
  commit that exists.
- **Do not weaken the gate in the same change that causes a regression.** If a change lowers a
  score, the baseline refresh belongs in a separate, reviewed pull request that says why the
  lower score is acceptable.
- **Changing a query setting** (for example the relevance floor) changes the settings hash, so
  the gate fails until a new baseline is approved. This is deliberate. The relevance floor
  change in this project did exactly that: its sweep and the before and after reports are in
  the evidence log.

## Waivers

The judge metrics (faithfulness and answer relevance) have no value because no judge has been
calibrated. The policy carries a waiver for them with a reason, a mitigation, an approver and
an expiry of 2027-03-31. After that date the gate fails until someone renews the waiver or a
calibrated judge produces real scores. The design calls for approval by a quality owner and a
security owner; this repository has one maintainer, so one approver is recorded.

## Evidence that the gate works

- A passing run: the Gate section at the top of the CI report shows PASS, with each rule, the
  waived judge metrics and the two launch-target warnings.
  See [the passing gate](screenshots/ci-gate-pass.png).
- The required checks: [branch protection](screenshots/branch-protection-required-checks.png).
- A deliberately bad change was proposed as a pull request and closed unmerged. It made the
  relevance filter far stricter, so the system stopped answering real questions. The gate
  failed on three rules and the merge was blocked:

  | Metric | Result | Baseline |
  |---|---|---|
  | Answered rate | 0.500 | 1.000 |
  | Citation recall | 0.500 | 0.950 |
  | Context precision | 0.500 | 0.681 |

  See [the failing gate](screenshots/ci-gate-fail.png) and
  [the blocked pull request](screenshots/gate-blocked-pr-checks.png).

The same change made the abstention rate rise to 1.000, because a system that refuses nearly
everything also refuses the questions it should refuse. Read alone, that number looks like an
improvement. The gate caught the change because it measures both sides.

## Limits

- The baseline comes from a mock model and a lexical embedder on 33 cases. The gate guards the
  pipeline's structure and its safety properties. It does not prove answer quality.
- A set this small gives wide intervals. The gate compares point values against the allowed
  drop, and the report shows the intervals next to them.
- Launch targets only warn today. They should become blocking when a real model and a
  calibrated judge exist.
- Branch protection is a GitHub setting, not code. It is recorded here and in the evidence log,
  but nothing in the repository can enforce it.
- The gate and its policy are only as good as the golden set. A hidden holdout set, as the
  design describes, is the guard against tuning to the visible cases.
