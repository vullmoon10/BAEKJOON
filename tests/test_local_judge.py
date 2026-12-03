from pathlib import Path

from rea.judge.runner import run_suite


def test_local_judge_accepts_matching_output(tmp_path: Path):
    source = tmp_path / "solution.py"
    tests = tmp_path / "tests"
    tests.mkdir()
    source.write_text("a, b = map(int, input().split())\nprint(a + b)\n", encoding="utf-8")
    (tests / "sample.in").write_text("3 4\n", encoding="utf-8")
    (tests / "sample.out").write_text("7\n", encoding="utf-8")
    results = run_suite(source, tests, time_limit=2, memory_limit_mb=256)
    assert [item.verdict for item in results] == ["AC"]


def test_local_judge_detects_wrong_answer(tmp_path: Path):
    source = tmp_path / "solution.py"
    tests = tmp_path / "tests"
    tests.mkdir()
    source.write_text("print(0)\n", encoding="utf-8")
    (tests / "sample.in").write_text("1\n", encoding="utf-8")
    (tests / "sample.out").write_text("1\n", encoding="utf-8")
    results = run_suite(source, tests)
    assert [item.verdict for item in results] == ["WA"]


def test_local_judge_detects_runtime_error(tmp_path: Path):
    source = tmp_path / "solution.py"
    tests = tmp_path / "tests"
    tests.mkdir()
    source.write_text("raise RuntimeError('boom')\n", encoding="utf-8")
    (tests / "sample.in").write_text("\n", encoding="utf-8")
    (tests / "sample.out").write_text("\n", encoding="utf-8")
    results = run_suite(source, tests)
    assert [item.verdict for item in results] == ["RE"]


def test_local_judge_detects_compile_error(tmp_path: Path):
    source = tmp_path / "solution.py"
    tests = tmp_path / "tests"
    tests.mkdir()
    source.write_text("if True print('bad')\n", encoding="utf-8")
    (tests / "sample.in").write_text("\n", encoding="utf-8")
    (tests / "sample.out").write_text("\n", encoding="utf-8")
    results = run_suite(source, tests)
    assert [item.verdict for item in results] == ["CE"]
