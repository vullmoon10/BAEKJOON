from __future__ import annotations

import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from REA import import_zip, merge_official_step5


def main() -> None:
    archive_path = ROOT / "BOJ-Study-full.zip"
    supplement_path = ROOT / "BOJ-Study-Step-05"
    if not archive_path.is_file():
        raise FileNotFoundError(archive_path)
    if not supplement_path.is_dir():
        raise FileNotFoundError(supplement_path)

    extracted, errors = import_zip(archive_path)
    if errors:
        raise RuntimeError(f"기존 문제 묶음 압축 해제 오류: {errors[:5]}")

    added = merge_official_step5(supplement_path, extracted)
    if added not in (0, 11):
        raise RuntimeError(f"5단계 추가 개수가 예상과 다름: {added}")

    with tempfile.NamedTemporaryFile(
        prefix="BOJ-Study-full-", suffix=".zip", dir=ROOT, delete=False
    ) as handle:
        temporary_archive = Path(handle.name)

    try:
        with zipfile.ZipFile(
            temporary_archive, "w", compression=zipfile.ZIP_DEFLATED,
            compresslevel=6
        ) as output:
            for path in sorted(extracted.rglob("*")):
                if path.is_file():
                    output.write(path, path.relative_to(extracted).as_posix())
        temporary_archive.replace(archive_path)
        shutil.copy2(archive_path, ROOT / "study.zip")
    finally:
        temporary_archive.unlink(missing_ok=True)

    print(f"기존 문제 묶음에 문자열 단계 노트북 11개 반영 완료 (이번 실행 추가: {added}개)")
    print("통합본 별칭 생성: study.zip")


if __name__ == "__main__":
    main()
