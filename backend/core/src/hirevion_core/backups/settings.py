"""`HV_BACKUP_*`: where backups go, when, how long they are kept, and the key that locks them."""

from __future__ import annotations

import base64
import binascii
import re
from pathlib import Path

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from hirevion_core.settings import repo_env_file


class BackupSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="HV_BACKUP_", extra="ignore", hide_input_in_errors=True
    )

    # AES-256 (32 bytes, base64; generated). Without it no backup can be read: keep a copy of it
    # apart from the backups and from the servers.
    key: SecretStr
    # Where they go: a folder (a disk or share of another machine), or a storage account of its
    # own when `azure_account` is set.
    folder: Path = Path("/backups")
    azure_account: str = ""
    azure_key: SecretStr = SecretStr("")
    azure_endpoint: str = ""
    azure_container: str = "hirevion-backups"
    # The hour of the daily backup, UTC.
    at: str = "20:30"
    keep_daily: int = Field(default=7, ge=1, le=60)
    keep_weekly: int = Field(default=4, ge=0, le=52)
    keep_monthly: int = Field(default=3, ge=0, le=36)
    # Restore the newest backup and check it, every so many days.
    test_every_days: int = Field(default=1, ge=1, le=31)
    # How many files of the object storage a tested restore reads back and compares.
    sample_files: int = Field(default=25, ge=1)
    # Where the tested restore puts its scratch database: another server, or the database's own.
    test_postgres_host: str = ""
    test_postgres_port: int = 5432
    test_database: str = "hirevion_restore_test"

    @field_validator("key")
    @classmethod
    def _is_a_key(cls, value: SecretStr) -> SecretStr:
        try:
            size = len(base64.b64decode(value.get_secret_value(), validate=True))
        except (binascii.Error, ValueError):
            size = 0
        if size != 32:
            raise ValueError("HV_BACKUP_KEY must be 32 random bytes in base64")
        return value

    @field_validator("at")
    @classmethod
    def _is_a_time(cls, value: str) -> str:
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
            raise ValueError("HV_BACKUP_AT is a time of day in UTC, like 20:30")
        return value

    @field_validator("test_database")
    @classmethod
    def _is_a_scratch_name(cls, value: str) -> str:
        """It is dropped before and after each test, so it can only be a name made for that."""
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,40}_restore_test", value):
            raise ValueError("HV_BACKUP_TEST_DATABASE must end in _restore_test")
        return value

    @model_validator(mode="after")
    def _has_an_account(self) -> BackupSettings:
        if self.azure_account and not self.azure_key.get_secret_value():
            raise ValueError("HV_BACKUP_AZURE_KEY is missing")
        return self

    def key_bytes(self) -> bytes:
        return base64.b64decode(self.key.get_secret_value())


def load_backup_settings() -> BackupSettings:
    return BackupSettings(_env_file=repo_env_file())  # type: ignore[call-arg]
