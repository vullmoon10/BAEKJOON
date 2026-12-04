from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import zipfile
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("rea_standalone", ROOT / "REA.py")
rea = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(rea)


def sample_notebook(code: str = "print(42)"):
    return {
        "cells": [
            {"cell_type": "markdown", "metadata": {}, "source": "# 1000. A+B\n\n[원문](https://www.acmicpc.net/problem/1000)"},
            {"cell_type": "markdown", "metadata": {}, "source": "## 문제 이해\n"},
            {"cell_type": "markdown", "metadata": {}, "source": "## 내 풀이\n"},
            {"cell_type": "code", "execution_count": 3, "metadata": {}, "outputs": [{"output_type": "stream", "name": "stdout", "text": "old"}], "source": code},
            {"cell_type": "markdown", "metadata": {}, "source": "## 오답 및 회고\n"},
        ],
        "metadata": {"problem_id": "1000"},
        "nbformat": 4,
        "nbformat_minor": 5,
    }


def configure_data_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))


def test_notebook_parser_finds_problem_and_solution_section(tmp_path):
    path = tmp_path / "my-notebook.ipynb"
    path.write_text(json.dumps(sample_notebook(), ensure_ascii=False), encoding="utf-8")
    item = rea.notebook_info(path.read_bytes(), str(path))
    assert item["id"] == "1000"
    assert item["title"] == "A+B"
    assert item["url"] == "https://www.acmicpc.net/problem/1000"
    assert item["code"] == "print(42)"
    assert item["cell_index"] == 3


def test_save_updates_only_solution_cell_and_clears_stale_output(tmp_path):
    path = tmp_path / "1000_A+B.ipynb"
    path.write_text(json.dumps(sample_notebook(), ensure_ascii=False), encoding="utf-8")
    item = rea.notebook_info(path.read_bytes(), str(path))
    index = rea.write_notebook_solution(item, "a, b = map(int, input().split())\nprint(a + b)")
    updated = json.loads(path.read_text(encoding="utf-8"))
    solution = updated["cells"][index]
    assert solution["source"] == "a, b = map(int, input().split())\nprint(a + b)"
    assert solution["outputs"] == []
    assert solution["execution_count"] is None
    assert "rea-solution" in solution["metadata"]["tags"]
    assert updated["cells"][0]["source"].startswith("# 1000. A+B")


def test_scan_deduplicates_problem_id_and_prefers_real_solution(tmp_path):
    empty = sample_notebook("# 여기에 풀이 코드를 작성하세요")
    complete = sample_notebook("print(42)")
    (tmp_path / "1000_empty.ipynb").write_text(json.dumps(empty, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "1000_complete.ipynb").write_text(json.dumps(complete, ensure_ascii=False), encoding="utf-8")
    found, warnings = rea.scan(tmp_path)
    assert len(found) == 1
    assert found[0]["id"] == "1000"
    assert found[0]["code"] == "print(42)"
    assert warnings


def test_zip_import_skips_path_traversal_entries(monkeypatch, tmp_path):
    configure_data_dir(monkeypatch, tmp_path)
    archive_path = tmp_path / "notebooks.zip"
    payload = json.dumps(sample_notebook(), ensure_ascii=False).encode("utf-8")
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("safe/1000_A+B.ipynb", payload)
        archive.writestr("../outside.ipynb", payload)
    destination, errors = rea.import_zip(archive_path)
    found, scan_errors = rea.scan(destination)
    assert len(found) == 1 and found[0]["id"] == "1000"
    assert errors and any("경로" in message for _, message in errors)
    assert not (tmp_path / "outside.ipynb").exists()


def test_database_migration_and_per_case_result_storage(monkeypatch, tmp_path):
    configure_data_dir(monkeypatch, tmp_path)
    db = rea.Database()
    problem = {
        "id": "1000", "title": "A+B", "url": "https://www.acmicpc.net/problem/1000",
        "path": str(tmp_path / "1000.ipynb"), "code": "print(1)",
        "hash": rea.digest("print(1)"), "cell_index": 2,
    }
    db.put_problem(problem)
    db.add_case("1000", "sample", "1 2\n", "3\n")
    case = db.cases("1000")[0]
    db.record("1000", "AC", "1개 테스트 통과", 0.02, [{
        "case_id": case["case_id"], "name": "sample", "verdict": "AC",
        "elapsed": 0.02, "actual": "3\n", "expected": "3\n",
    }])
    assert db.problem("1000")["cell_index"] == 2
    assert db.case_results("1000")[0]["verdict"] == "AC"
    db.close()


@pytest.mark.parametrize(
    ("code", "stdin", "expected", "strict", "wanted"),
    [
        ("print('1 2')", "", "1  2\n", False, "AC"),
        ("print('1 2')", "", "1  2\n", True, "WA"),
        ("print(9)", "", "9\n", False, "AC"),
        ("print(9)", "", "8\n", False, "WA"),
        ("raise RuntimeError('x')", "", "", False, "RE"),
        ("def broken(:\n pass", "", "", False, "CE"),
    ],
)
def test_judge_verdicts(code, stdin, expected, strict, wanted):
    verdict, detail, elapsed, rows = rea.judge(
        code, [{"name": "case", "input": stdin, "expected": expected}],
        2.0, 256, 1, strict,
    )
    assert verdict == wanted
    assert len(rows) == 1
    assert rows[0]["verdict"] == wanted


def test_memory_limit_is_enforced():
    verdict, _, _, _ = rea.execute(
        "block = bytearray(512 * 1024 * 1024)", "", 6.0, 128, 1
    )
    assert verdict == "MLE"


def test_git_sync_pushes_only_the_notebook_file(tmp_path):
    git = rea.shutil.which("git")
    if not git:
        pytest.skip("Git is not installed")

    origin = tmp_path / "origin.git"
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run([git, "init", "--bare", str(origin)], check=True, capture_output=True)
    subprocess.run([git, "init", "-b", "main", str(repo)], check=True, capture_output=True)
    def run(*args):
        return subprocess.run([git, "-C", str(repo), *args], check=True, capture_output=True, text=True)
    run("config", "user.name", "REA Test")
    run("config", "user.email", "rea-test@example.invalid")
    notes = repo / "notes.txt"
    notes.write_text("original\n", encoding="utf-8")
    notebook = repo / "notebooks" / "1000.ipynb"
    notebook.parent.mkdir()
    notebook.write_text("version 1\n", encoding="utf-8")
    run("add", ".")
    run("commit", "-m", "initial")
    run("remote", "add", "origin", str(origin))
    run("push", "-u", "origin", "main")

    notes.write_text("local staged change\n", encoding="utf-8")
    notebook.write_text("version 2\n", encoding="utf-8")
    run("add", "notes.txt")
    result = rea.git_publish_notebook(notebook, "1000")
    assert "GitHub 반영 완료" in result
    remote_notebook = subprocess.run(
        [git, "--git-dir", str(origin), "show", "main:notebooks/1000.ipynb"],
        check=True, capture_output=True, text=True,
    ).stdout
    remote_notes = subprocess.run(
        [git, "--git-dir", str(origin), "show", "main:notes.txt"],
        check=True, capture_output=True, text=True,
    ).stdout
    assert remote_notebook == "version 2\n"
    assert remote_notes == "original\n"
    staged = subprocess.run(
        [git, "-C", str(repo), "diff", "--cached", "--quiet", "--", "notes.txt"]
    )
    assert staged.returncode == 1
