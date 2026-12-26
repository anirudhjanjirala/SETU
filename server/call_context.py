"""One immutable context per call. Language changes replace the current snapshot."""

import re
from dataclasses import dataclass

from server.call_state import LANGUAGE_NAMES, LanguageCode
from server.configuration import BusinessConfig
from server.tools import hospital_tools


@dataclass(frozen=True)
class CallContext:
    tenant_id: str
    branch_id: str
    agent_id: str
    call_id: str
    customer_id: str | None
    active_language: LanguageCode
    enabled_tool_ids: frozenset[str]

    def __post_init__(self):
        for key in ("tenant_id", "branch_id", "agent_id", "call_id", "customer_id"):
            value = getattr(self, key)
            if key == "customer_id" and value is None:
                continue
            if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", value):
                raise ValueError(f"Invalid {key}.")
        if not isinstance(self.active_language, str) or self.active_language not in LANGUAGE_NAMES:
            raise ValueError("Unsupported active language.")
        if not isinstance(self.enabled_tool_ids, frozenset) or not self.enabled_tool_ids <= hospital_tools.enabled_ids:
            raise ValueError("Invalid enabled tool IDs.")

    @classmethod
    def from_config(cls, config: BusinessConfig, call_id: str, language: LanguageCode,
                    customer_id: str | None = None) -> "CallContext":
        return cls(config.business.tenant_id, config.branch.branch_id, config.agent.agent_id,
                   call_id, customer_id, language, config.enabled_tool_ids)
