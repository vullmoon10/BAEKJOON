import json
from pathlib import Path

from .models import Collection


def write_catalog(collection: Collection, output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / "catalog.json"
    target.write_text(
        json.dumps(collection.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return target
