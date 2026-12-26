"""Local adapters for the existing recording and JSON log formats."""

import json
from pathlib import Path
from typing import Protocol

from server.call_context import CallContext
from server.configuration import CallFiles
from server.recorder import CallRecorder


class RecordingStorage(Protocol):
    def save(self, recorder: CallRecorder) -> str | None: ...


class CallRepository(Protocol):
    def save(self, context: CallContext, payload: dict) -> None: ...


class LocalRecordingStorage:
    def __init__(self, files: CallFiles):
        self.files = files

    def save(self, recorder: CallRecorder) -> str | None:
        if not self.files.recording_enabled:
            return None
        return recorder.save_mp3()


class JsonCallRepository:
    def __init__(self, files: CallFiles):
        self.files = files

    def save(self, context: CallContext, payload: dict) -> None:
        if not self.files.logging_enabled:
            return
        directory: Path = self.files.directory
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"call-{context.call_id}.json"
        with path.open("x", encoding="utf-8") as output:
            json.dump(payload, output, ensure_ascii=False, indent=2)
