import json
from pathlib import Path

from REA import merge_official_step5, notebook_info


STEP5 = {
    "27866", "2743", "9086", "11654", "11720", "10809",
    "2675", "1152", "2908", "5622", "11718",
}


def test_official_step5_supplement_has_all_eleven_problems():
    root = Path(__file__).resolve().parents[1] / "BOJ-Study-Step-05"
    manifest = json.loads((root / "step.json").read_text(encoding="utf-8"))
    assert manifest["step"] == 5
    assert manifest["title"] == "문법 5. 문자열"
    assert {str(p["problem_id"]) for p in manifest["problems"]} == STEP5
    notebooks = list((root / "05_문자열").glob("*.ipynb"))
    assert len(notebooks) == 11
    found = {
        notebook_info(path.read_bytes(), str(path))["id"]
        for path in notebooks
    }
    assert found == STEP5


def test_step5_merge_adds_only_missing_problem_ids(tmp_path):
    source = Path(__file__).resolve().parents[1] / "BOJ-Study-Step-05"
    destination = tmp_path / "BOJ_Study"
    existing = destination / "already-there"
    existing.mkdir(parents=True)
    (existing / "27866.ipynb").write_text(json.dumps({
        "cells": [{"cell_type": "markdown", "metadata": {},
                   "source": ["# 27866. 기존 노트북\\n"]},
                  {"cell_type": "code", "metadata": {},
                   "execution_count": None, "outputs": [], "source": ["print('keep')"]}],
        "metadata": {}, "nbformat": 4, "nbformat_minor": 5
    }), encoding="utf-8")

    added = merge_official_step5(source, destination)
    assert added == 10
    assert (existing / "27866.ipynb").is_file()
    merged = list((destination / "05_문자열").glob("*.ipynb"))
    assert len(merged) == 10
    ids = {notebook_info(p.read_bytes(), str(p))["id"] for p in merged}
    assert ids == STEP5 - {"27866"}



def test_step5_merge_registers_stage_in_main_catalog(tmp_path):
    source = Path(__file__).resolve().parents[1] / "BOJ-Study-Step-05"
    destination = tmp_path / "BOJ_Study"
    destination.mkdir()
    (destination / "catalog.json").write_text(json.dumps({
        "problem_count": 0, "steps": []
    }), encoding="utf-8")

    merge_official_step5(source, destination)

    catalog = json.loads((destination / "catalog.json").read_text(encoding="utf-8"))
    step5 = next(step for step in catalog["steps"] if step["step_id"] == 5)
    assert step5["title"] == "문법 5. 문자열"
    assert len(step5["problems"]) == 11
    assert catalog["problem_count"] == 11
