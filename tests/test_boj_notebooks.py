from pathlib import Path

import nbformat

from rea.adapters.boj.notebooks import export_notebooks
from rea.core.models import Problem, Step


def test_export_notebooks_creates_valid_study_notebook(tmp_path: Path):
    problem = Problem(
        problem_id=1000,
        title="A+B",
        url="https://www.acmicpc.net/problem/1000",
        step_id=1,
        step_title="입출력과 사칙연산",
        description="두 수의 합을 출력한다.",
    )
    step = Step(
        step_id=1,
        title="입출력과 사칙연산",
        url="https://www.acmicpc.net/step/1",
        problems=[problem],
    )

    count = export_notebooks([step], tmp_path)

    assert count == 1
    files = list(tmp_path.rglob("*.ipynb"))
    assert len(files) == 1
    notebook = nbformat.read(files[0], as_version=4)
    nbformat.validate(notebook)
    assert "1000. A+B" in notebook.cells[0].source
    assert any(cell.cell_type == "code" for cell in notebook.cells)
    assert "문제 요약" in notebook.cells[0].source
