from pathlib import Path

from .models import BulletBank


def load_bank(path: str = "data/bullet_bank.json") -> BulletBank:
    return BulletBank.model_validate_json(Path(path).read_text(encoding="utf-8"))
