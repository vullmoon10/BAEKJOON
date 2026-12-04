from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_cli_scan_reports_unique_notebooks(tmp_path):
    notebook = {
        "metadata": {"problem_id": "2557"},
        "cells": [
            {"cell_type": "markdown", "metadata": {}, "source": "# 2557. Hello World"},
            {"cell_type": "markdown", "metadata": {}, "source": "## 내 풀이"},
            {"cell_type": "code", "metadata": {}, "outputs": [], "execution_count": None, "source": "print('Hello World')"},
        ],
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    (tmp_path / "2557_Hello_World.ipynb").write_text(
        json.dumps(notebook, ensure_ascii=False), encoding="utf-8"
    )
    result = subprocess.run(
        [sys.executable, str(ROOT / "REA.py"), "--scan", str(tmp_path)],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert result.returncode == 0
    assert "Found 1 unique problem notebooks" in result.stdout
    assert "2557" in result.stdout


def test_notebook_parser_handles_legacy_source_as_list(tmp_path):
    import importlib.util

    spec = importlib.util.spec_from_file_location("rea_extra", ROOT / "REA.py")
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    path = tmp_path / "BOJ_1234_legacy.ipynb"
    notebook = {
        "metadata": {},
        "cells": [
            {"cell_type": "markdown", "metadata": {}, "source": ["# Legacy problem\n", "https://www.acmicpc.net/problem/1234"]},
            {"cell_type": "code", "metadata": {"tags": ["solution"]}, "outputs": [], "execution_count": None, "source": ["print(1)\n"]},
        ],
        "nbformat": 4,
        "nbformat_minor": 2,
    }
    path.write_text(json.dumps(notebook), encoding="utf-8")
    item = module.notebook_info(path.read_bytes(), str(path))
    assert item["id"] == "1234"
    assert item["code"] == "print(1)\n"


@pytest.mark.parametrize("limit", [float("nan"), float("inf"), -1])
def test_execute_rejects_invalid_time_limits(tmp_path, limit):
    import importlib.util

    spec = importlib.util.spec_from_file_location("rea_extra_limits", ROOT / "REA.py")
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    verdict, detail, _, _ = module.execute("print(1)", "", limit, 256, 1)
    assert verdict == "JE"
    assert "시간 제한" in detail


def test_problem_id_is_inferred_from_markdown_url(tmp_path):
    import importlib.util

    spec = importlib.util.spec_from_file_location("rea_url_id", ROOT / "REA.py")
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    path = tmp_path / "legacy.ipynb"
    notebook = {
        "metadata": {},
        "cells": [
            {"cell_type": "markdown", "metadata": {}, "source": "# Old title\n\nhttps://www.acmicpc.net/problem/10809"},
            {"cell_type": "code", "metadata": {"tags": ["solution"]}, "outputs": [], "execution_count": None, "source": "print(1)"},
        ],
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    path.write_text(json.dumps(notebook), encoding="utf-8")
    item = module.notebook_info(path.read_bytes(), str(path))
    assert item["id"] == "10809"
    assert item["url"] == "https://www.acmicpc.net/problem/10809"


def test_problem_id_is_inferred_from_exact_numeric_filename(tmp_path):
    import importlib.util

    spec = importlib.util.spec_from_file_location("rea_numeric_id", ROOT / "REA.py")
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    path = tmp_path / "2557.ipynb"
    notebook = {
        "metadata": {},
        "cells": [
            {"cell_type": "markdown", "metadata": {}, "source": "# Hello World"},
            {"cell_type": "code", "metadata": {"tags": ["solution"]}, "outputs": [], "execution_count": None, "source": "print('Hello World')"},
        ],
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    path.write_text(json.dumps(notebook), encoding="utf-8")
    item = module.notebook_info(path.read_bytes(), str(path))
    assert item["id"] == "2557"
