"""Shared local knowledge source for doctor search and hospital tools."""

import json
from functools import lru_cache
from pathlib import Path
from typing import Protocol

HOSPITAL_PATH = Path(__file__).resolve().parent.parent / "data" / "hospital.json"


class KnowledgeProvider(Protocol):
    path: Path

    def load(self) -> dict: ...


@lru_cache(maxsize=1)
def _read_snapshot(path: Path, modified_ns: int) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Hospital knowledge must be a JSON object.")
    return data


class HospitalKnowledge:
    path = HOSPITAL_PATH

    def load(self) -> dict:
        return _read_snapshot(self.path, self.path.stat().st_mtime_ns)


knowledge: KnowledgeProvider = HospitalKnowledge()
