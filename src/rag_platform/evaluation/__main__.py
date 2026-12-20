"""Command line: python -m rag_platform.evaluation

Runs a golden set through the local stack and writes a JSON and a Markdown report.
Exit code: 0 the report was written, 1 a deterministic check failed (only with --strict),
2 the run could not be carried out.
"""

from __future__ import annotations

import argparse
import asyncio
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from rag_platform.evaluation.dataset import DatasetError, load_dataset
from rag_platform.evaluation.report import write_report
from rag_platform.evaluation.runner import RunError, run_evaluation


def _git(*args: str) -> str | None:
    try:
        done = subprocess.run(  # noqa: S603
            ["git", *args],  # noqa: S607
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _git_state() -> tuple[str, bool]:
    sha = _git("rev-parse", "--short", "HEAD") or "unknown"
    return sha, bool(_git("status", "--porcelain"))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m rag_platform.evaluation", description=__doc__.splitlines()[0]
    )
    parser.add_argument("--dataset", type=Path, default=Path("eval/datasets/golden-v1"))
    parser.add_argument("--out", type=Path, default=Path("eval-report"))
    parser.add_argument(
        "--git-sha", default=None, help="override the commit recorded in the report"
    )
    parser.add_argument(
        "--strict", action="store_true", help="exit 1 if any deterministic check fails"
    )
    args = parser.parse_args(argv)
    try:
        dataset = load_dataset(args.dataset)
    except DatasetError as exc:
        print(f"dataset error: {exc}", file=sys.stderr)
        return 2
    sha, dirty = _git_state()
    if args.git_sha:
        sha = args.git_sha
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        try:
            run = asyncio.run(
                run_evaluation(dataset, workdir=Path(work), git_sha=sha, git_dirty=dirty)
            )
        except RunError as exc:
            print(f"evaluation could not run: {exc}", file=sys.stderr)
            return 2
    json_path, markdown_path = write_report(run, args.out)
    failing = sum(1 for result in run.results if not result.checks_passed)
    print(f"{len(run.results)} cases, {failing} with a failed deterministic check")
    print(f"report: {markdown_path}")
    print(f"data:   {json_path}")
    return 1 if args.strict and failing else 0


if __name__ == "__main__":
    raise SystemExit(main())
