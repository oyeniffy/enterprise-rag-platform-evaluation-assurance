import asyncio
import re
from pathlib import Path

from rag_platform.evaluation.dataset import load_dataset
from rag_platform.evaluation.report import render_markdown
from rag_platform.evaluation.runner import run_evaluation

GOLDEN = Path(__file__).resolve().parents[2] / "eval" / "datasets" / "golden-v1"
_UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")


def test_every_table_row_has_the_same_number_of_columns(tmp_path: Path) -> None:
    run = asyncio.run(run_evaluation(load_dataset(GOLDEN), workdir=tmp_path, git_sha="abc1234"))
    tables: list[list[str]] = []
    current: list[str] = []
    for line in render_markdown(run).splitlines():
        if line.startswith("|"):
            current.append(line)
        elif current:
            tables.append(current)
            current = []
    if current:
        tables.append(current)
    assert tables
    for rows in tables:
        counts = {len(_UNESCAPED_PIPE.findall(row)) for row in rows}
        assert len(counts) == 1, f"uneven columns in the table starting {rows[0]}"
