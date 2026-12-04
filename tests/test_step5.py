import json
import zipfile
from pathlib import Path

from REA import notebook_info

STEP5 = {
    "27866", "2743", "9086", "11654", "11720", "10809",
    "2675", "1152", "2908", "5622", "11718",
}


def test_integrated_archive_contains_step5_and_catalog():
    archive = Path(__file__).resolve().parents[1] / "BOJ-Study-full.zip"
    with zipfile.ZipFile(archive) as bundle:
        names = bundle.namelist()
        notebooks = [name for name in names if name.endswith(".ipynb")]
        assert len(notebooks) == 572
        catalog_name = next(name for name in names if name.rsplit("/", 1)[-1] == "catalog.json")
        catalog = json.loads(bundle.read(catalog_name).decode("utf-8-sig"))
        stage5 = [step for step in catalog["steps"] if int(step["step_id"]) == 5]
        assert len(stage5) == 1
        assert {str(p["problem_id"]) for p in stage5[0]["problems"]} == STEP5
        found = set()
        for name in notebooks:
            info = notebook_info(bundle.read(name), name)
            if info and info["id"] in STEP5:
                found.add(info["id"])
        assert found == STEP5
