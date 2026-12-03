import re
from pathlib import Path

import nbformat
from nbformat.v4 import new_code_cell, new_markdown_cell, new_notebook

from rea.core.models import Problem, Step


def _safe_name(value: str) -> str:
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value)
    value = re.sub(r"\s+", "_", value).strip("._ ")
    return value[:90] or "untitled"


def _find_existing(problem_id: int, existing_dir: Path | None) -> list[Path]:
    """Find notebooks whose filename contains the problem ID as a numeric token.

    Parent directory names are deliberately ignored to avoid mapping every
    notebook below a folder named after a problem to that same problem.
    """
    if existing_dir is None or not existing_dir.exists():
        return []

    matches: list[Path] = []
    for path in existing_dir.rglob("*.ipynb"):
        tokens = re.findall(
            r"(?<![A-Za-z0-9])(?:boj[_ -]*)?(\d+)(?!\d)",
            path.stem,
            flags=re.IGNORECASE,
        )
        if str(problem_id) in tokens:
            matches.append(path)
    return sorted(matches)


def _copy_code_cells(paths: list[Path]) -> list[str]:
    sources: list[str] = []
    for path in paths:
        try:
            notebook = nbformat.read(path, as_version=4)
        except Exception:
            # A malformed legacy notebook should not stop collection.
            continue
        for cell in notebook.cells:
            if cell.cell_type == "code" and cell.source.strip():
                sources.append(cell.source)
    return sources


def build_notebook(step: Step, problem: Problem,
                   existing_dir: Path | None = None):
    matches = _find_existing(problem.problem_id, existing_dir)
    problem.existing_solution_paths = [str(path) for path in matches]
    description = f"\n\n**문제 요약:** {problem.description}" if problem.description else ""
    cells = [
        new_markdown_cell(
            f"# {problem.problem_id}. {problem.title}\n\n"
            f"- 단계: {step.step_id}. {step.title}\n"
            f"- 원문: [{problem.url}]({problem.url})"
            f"{description}\n\n"
            "> 문제 전문과 예제는 원문 링크에서 확인하고, 이 노트북에는 풀이와 학습 기록을 작성합니다."
        ),
        new_markdown_cell("## 문제 이해\n\n- 핵심 조건:\n- 입력/출력 형식:\n- 예외 조건:"),
        new_markdown_cell("## 풀이 아이디어\n\n"),
        new_markdown_cell("## 복잡도 분석\n\n- 시간 복잡도:\n- 공간 복잡도:"),
    ]
    for source in _copy_code_cells(matches):
        cells.append(new_markdown_cell("## 기존 풀이"))
        cells.append(new_code_cell(source))
    cells.extend([
        new_markdown_cell("## 내 풀이"),
        new_code_cell("# 여기에 풀이 코드를 작성하세요"),
        new_markdown_cell("## 오답 및 회고\n\n"),
    ])
    return new_notebook(cells=cells)


def export_notebooks(steps: list[Step], output_dir: Path,
                     existing_dir: Path | None = None,
                     overwrite: bool = False) -> int:
    """Export notebooks; preserve existing user-edited notebooks by default."""
    count = 0
    for step in steps:
        step_dir = output_dir / f"{step.step_id:02d}_{_safe_name(step.title)}"
        for problem in step.problems:
            matches = _find_existing(problem.problem_id, existing_dir)
            problem.existing_solution_paths = [str(path) for path in matches]

            problem_dir = step_dir / f"{problem.problem_id}_{_safe_name(problem.title)}"
            problem_dir.mkdir(parents=True, exist_ok=True)
            target = problem_dir / f"{problem.problem_id}_{_safe_name(problem.title)}.ipynb"
            if target.exists() and not overwrite:
                continue

            notebook = build_notebook(step, problem, existing_dir)
            nbformat.write(notebook, target)
            count += 1
    return count
