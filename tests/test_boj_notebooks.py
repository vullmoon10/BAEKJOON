from pathlib import Path

import nbformat

from rea.adapters.boj.notebooks import _find_existing, export_notebooks
from rea.core.models import Problem, Step


def make_step() -> Step:
    problem = Problem(
        problem_id=1000,
        title="A+B",
        url="https://www.acmicpc.net/problem/1000",
        step_id=1,
        step_title="입출력과 사칙연산",
        description="두 수의 합을 출력한다.",
    )
    return Step(
        step_id=1,
        title="입출력과 사칙연산",
        url="https://www.acmicpc.net/step/1",
        problems=[problem],
    )


def test_export_notebooks_creates_valid_study_notebook(tmp_path: Path):
    step = make_step()

    count = export_notebooks([step], tmp_path)

    assert count == 1
    files = list(tmp_path.rglob("*.ipynb"))
    assert len(files) == 1
    notebook = nbformat.read(files[0], as_version=4)
    nbformat.validate(notebook)
    assert "1000. A+B" in notebook.cells[0].source
    assert any(cell.cell_type == "code" for cell in notebook.cells)
    assert "문제 요약" in notebook.cells[0].source


def test_existing_notebook_is_preserved_unless_overwrite_is_requested(tmp_path: Path):
    step = make_step()
    assert export_notebooks([step], tmp_path) == 1
    target = next(tmp_path.rglob("*.ipynb"))
    target.write_text("user-edited-content", encoding="utf-8")

    assert export_notebooks([step], tmp_path) == 0
    assert target.read_text(encoding="utf-8") == "user-edited-content"

    assert export_notebooks([step], tmp_path, overwrite=True) == 1
    notebook = nbformat.read(target, as_version=4)
    nbformat.validate(notebook)
    assert "1000. A+B" in notebook.cells[0].source


def test_existing_solution_mapping_uses_filename_not_parent_directory(tmp_path: Path):
    misleading_dir = tmp_path / "1000"
    misleading_dir.mkdir()
    (misleading_dir / "unrelated.ipynb").write_text("not a solution", encoding="utf-8")

    solution_dir = tmp_path / "solutions"
    solution_dir.mkdir()
    solution = solution_dir / "BOJ_1000_A+B.ipynb"
    nbformat.write(nbformat.v4.new_notebook(), solution)

    assert _find_existing(1000, tmp_path) == [solution]


def test_export_records_existing_solution_paths_in_problem_metadata(tmp_path: Path):
    existing = tmp_path / "existing"
    existing.mkdir()
    solution = existing / "1000.py.ipynb"
    nbformat.write(nbformat.v4.new_notebook(), solution)

    step = make_step()
    output = tmp_path / "output"
    export_notebooks([step], output, existing_dir=existing)

    assert step.problems[0].existing_solution_paths == [str(solution)]
