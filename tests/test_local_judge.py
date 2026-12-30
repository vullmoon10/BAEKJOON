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



def test_local_judge_detects_time_limit_exceeded(tmp_path: Path):
    source = tmp_path / "solution.py"
    tests = tmp_path / "tests"
    tests.mkdir()
    source.write_text("while True:\n    pass\n", encoding="utf-8")
    (tests / "sample.in").write_text("", encoding="utf-8")
    (tests / "sample.out").write_text("", encoding="utf-8")
    results = run_suite(source, tests, time_limit=0.2, memory_limit_mb=256)
    assert [item.verdict for item in results] == ["TLE"]


def test_local_judge_detects_output_limit_exceeded(tmp_path: Path):
    source = tmp_path / "solution.py"
    tests = tmp_path / "tests"
    tests.mkdir()
    source.write_text("while True:\n    print('x' * 8192)\n", encoding="utf-8")
    (tests / "sample.in").write_text("", encoding="utf-8")
    (tests / "sample.out").write_text("", encoding="utf-8")
    results = run_suite(
        source, tests, time_limit=2, memory_limit_mb=256, output_limit_mb=1
    )
    assert [item.verdict for item in results] == ["OLE"]


def test_local_judge_ignores_whitespace_differences(tmp_path: Path):
    source = tmp_path / "solution.py"
    tests = tmp_path / "tests"
    tests.mkdir()
    source.write_text("print('  12   34  ')\n", encoding="utf-8")
    (tests / "sample.in").write_text("", encoding="utf-8")
    (tests / "sample.out").write_text("12 34\n", encoding="utf-8")
    results = run_suite(source, tests)
    assert [item.verdict for item in results] == ["AC"]


def test_local_judge_reports_missing_expected_file(tmp_path: Path):
    source = tmp_path / "solution.py"
    tests = tmp_path / "tests"
    tests.mkdir()
    source.write_text("print(1)\n", encoding="utf-8")
    (tests / "sample.in").write_text("", encoding="utf-8")
    results = run_suite(source, tests)
    assert [item.verdict for item in results] == ["CONFIG_ERROR"]


def test_local_judge_continues_after_a_failed_case(tmp_path: Path):
    source = tmp_path / "solution.py"
    tests = tmp_path / "tests"
    tests.mkdir()
    source.write_text("print(input())\n", encoding="utf-8")
    (tests / "01-wrong.in").write_text("first\n", encoding="utf-8")
    (tests / "01-wrong.out").write_text("not-first\n", encoding="utf-8")
    (tests / "02-correct.in").write_text("second\n", encoding="utf-8")
    (tests / "02-correct.out").write_text("second\n", encoding="utf-8")
    results = run_suite(source, tests)
    assert [item.verdict for item in results] == ["WA", "AC"]
