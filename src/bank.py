import os
import shutil
from pathlib import Path

from .models import BulletBank


def load_bank(path: str = "data/bullet_bank.json") -> BulletBank:
    return BulletBank.model_validate_json(Path(path).read_text(encoding="utf-8"))


def save_bank(bank: BulletBank, path: str) -> None:
    p = Path(path)
    if p.exists():
        shutil.copy(p, str(p) + ".bak")
    tmp = Path(str(p) + ".tmp")
    tmp.write_text(bank.model_dump_json(indent=2), encoding="utf-8")
    os.replace(tmp, p)
