import os
import shutil
from datetime import datetime
from pathlib import Path

from .models import BulletBank


def load_bank(path: str = "data/bullet_bank.json") -> BulletBank:
    return BulletBank.model_validate_json(Path(path).read_text(encoding="utf-8"))


def save_bank(bank: BulletBank, path: str) -> None:
    p = Path(path)
    if p.exists():
        backup = Path(str(p) + ".bak")
        if backup.exists():
            timestamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
            backup = Path(f"{p}.bak.{timestamp}")
        shutil.copy2(p, backup)
    tmp = Path(str(p) + ".tmp")
    tmp.write_text(bank.model_dump_json(indent=2), encoding="utf-8")
    os.replace(tmp, p)
