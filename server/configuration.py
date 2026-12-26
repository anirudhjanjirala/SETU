"""Validated local settings. Keep the original YAML mapping for prompt rendering."""

from dataclasses import dataclass, field
from datetime import time
from pathlib import Path
from typing import Protocol

import yaml

from server.booking_engine import IST, OPD_END_HOUR, OPD_START_HOUR
from server.call_state import LANGUAGE_NAMES, LanguageCode
from server.knowledge import knowledge
from server.tools import ToolRegistry, hospital_tools

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "business.yaml"


class ConfigurationError(ValueError):
    """Only describe known fields, never include input values."""


def _text(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError(f"{field_name} must be a non-empty string.")
    return value.strip()


def _names(value: object, field_name: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not value:
        raise ConfigurationError(f"{field_name} must be a non-empty list.")
    names = tuple(_text(item, field_name) for item in value)
    if len(set(names)) != len(names):
        raise ConfigurationError(f"{field_name} contains duplicates.")
    return names


@dataclass(frozen=True)
class BusinessIdentity:
    company: str
    tenant_id: str = "local-development"


@dataclass(frozen=True)
class Branch:
    name: str
    location: str
    branch_id: str = "secunderabad"


@dataclass(frozen=True)
class Employee:
    name: str
    purpose: str
    agent_id: str = "neha"


@dataclass(frozen=True)
class Voice:
    default: str
    options: tuple[str, ...]


@dataclass(frozen=True)
class WorkingHours:
    start: time
    end: time
    timezone: str

    def __post_init__(self):
        if self.start >= self.end:
            raise ConfigurationError("Working hours must end after they start.")


@dataclass(frozen=True)
class CallFiles:
    directory: Path
    recording_enabled: bool = True
    logging_enabled: bool = True

    def __post_init__(self):
        if not isinstance(self.directory, Path) or not self.directory.is_absolute():
            raise ConfigurationError("Call directory must be an absolute path.")
        if self.directory.exists() and not self.directory.is_dir():
            raise ConfigurationError("Call directory must be a directory.")
        if type(self.recording_enabled) is not bool or type(self.logging_enabled) is not bool:
            raise ConfigurationError("Recording and logging settings must be booleans.")


@dataclass(frozen=True)
class BusinessConfig:
    business: BusinessIdentity
    branch: Branch
    agent: Employee
    voice: Voice
    languages: tuple[LanguageCode, ...]
    hours: WorkingHours
    enabled_tool_ids: frozenset[str]
    knowledge_path: Path
    files: CallFiles
    settings: dict = field(repr=False)


class BusinessConfigProvider(Protocol):
    def load(self, path: Path = CONFIG_PATH) -> BusinessConfig: ...


class YamlBusinessConfig:
    def __init__(self, registry: ToolRegistry):
        self.registry = registry

    def load(self, path: Path = CONFIG_PATH) -> BusinessConfig:
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, yaml.YAMLError):
            raise ConfigurationError("Cannot read business YAML. Check file access and syntax.") from None
        if not isinstance(data, dict):
            raise ConfigurationError("Business YAML must contain a mapping.")
        voice = data.get("voice")
        if not isinstance(voice, dict):
            raise ConfigurationError("voice must be a mapping.")
        default = _text(voice.get("default"), "voice.default")
        options = _names(voice.get("options", [default]), "voice.options")
        if default not in options:
            raise ConfigurationError("voice.default must be included in voice.options.")
        languages = _names(data.get("supported_languages", list(LANGUAGE_NAMES)), "supported_languages")
        if set(languages) != set(LANGUAGE_NAMES):
            raise ConfigurationError("The local language engine requires te, hi, ta and en.")
        vad = data.get("vad", {})
        if not isinstance(vad, dict):
            raise ConfigurationError("vad must be a mapping.")
        for key in ("silence_duration_ms", "prefix_padding_ms"):
            if key in vad and (type(vad[key]) is not int or vad[key] < 0):
                raise ConfigurationError(f"vad.{key} must be a non-negative integer.")
        for key in ("contacts", "timings"):
            if not isinstance(data.get(key, {}), dict):
                raise ConfigurationError(f"{key} must be a mapping.")
        for key in ("policies", "custom_vocabulary"):
            if not isinstance(data.get(key, []), list):
                raise ConfigurationError(f"{key} must be a list.")
        if not knowledge.path.is_file():
            raise ConfigurationError("Hospital knowledge file is missing.")
        return BusinessConfig(
            business=BusinessIdentity(_text(data.get("company"), "company")),
            branch=Branch(_text(data.get("branch"), "branch"), _text(data.get("location"), "location")),
            agent=Employee(_text(data.get("agent_name"), "agent_name"), _text(data.get("purpose"), "purpose")),
            voice=Voice(default, options),
            languages=languages,
            hours=WorkingHours(time(OPD_START_HOUR), time(OPD_END_HOUR), str(IST)),
            enabled_tool_ids=self.registry.enabled_ids,
            knowledge_path=knowledge.path,
            files=CallFiles(ROOT / "logs"),
            settings=data,
        )


business_config: BusinessConfigProvider = YamlBusinessConfig(hospital_tools)
