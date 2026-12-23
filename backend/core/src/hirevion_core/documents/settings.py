"""Document pipeline settings (`HV_CLAMAV_*`, `HV_DOCUMENTS_SCAN`). Locally ClamAV runs in the
`core` compose profile on 127.0.0.1:3310."""

from __future__ import annotations

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from hirevion_core.settings import repo_env_file


class DocumentSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HV_", extra="ignore", hide_input_in_errors=True)

    clamav_host: str = "127.0.0.1"
    clamav_port: int = 3310
    # Scanning may be switched off only outside production (ClamAV's first start is slow).
    documents_scan: bool = True
    environment: str = "development"
    # How many resumes one worker process reads, and how many it screens, at the same time
    # (ADR-0132). Most of that time is spent waiting for the AI vendor. More need a higher limit
    # with the vendor, and about 40 MB of memory each.
    documents_at_once: int = Field(4, ge=1, le=32)
    screening_at_once: int = Field(4, ge=1, le=32)

    @model_validator(mode="after")
    def _scan_in_production(self) -> DocumentSettings:
        if self.environment == "production" and not self.documents_scan:
            raise ValueError("HV_DOCUMENTS_SCAN cannot be false in production")
        return self


def load_document_settings() -> DocumentSettings:
    return DocumentSettings(_env_file=repo_env_file())  # type: ignore[call-arg]
