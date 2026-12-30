"""Where backups are kept: a folder, or a container of a storage account. And the object storage
they are taken from."""

from __future__ import annotations

import os
import shutil
from collections.abc import Iterator
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError
from azure.storage.blob import BlobServiceClient, ContainerClient

from hirevion_core.backups.settings import BackupSettings
from hirevion_core.storage.service import load_storage_settings


class Target(Protocol):
    """Names are paths with `/`. `put` leaves either the whole file or none."""

    def put(self, name: str, source: Path) -> None: ...
    def get(self, name: str, to: Path) -> None: ...
    def names(self, prefix: str) -> Iterator[str]: ...
    def delete(self, name: str) -> None: ...


class FolderTarget:
    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def _path(self, name: str) -> Path:
        path = (self._folder / name).resolve()
        if not path.is_relative_to(self._folder.resolve()):
            raise ValueError(f"not a name in the backup folder: {name}")
        return path

    def put(self, name: str, source: Path) -> None:
        path = self._path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        half = path.with_name(f"{path.name}.part")
        with source.open("rb") as data, half.open("wb") as out:
            shutil.copyfileobj(data, out, 1 << 20)
            out.flush()
            os.fsync(out.fileno())
        half.replace(path)

    def get(self, name: str, to: Path) -> None:
        shutil.copyfile(self._path(name), to)

    def names(self, prefix: str) -> Iterator[str]:
        # `os.walk` learns from the listing itself what is a file: asking for each one again is
        # slow on a network share.
        root = self._folder.resolve()
        found = [
            (Path(folder) / file).relative_to(root).as_posix()
            for folder, _, files in os.walk(self._path(prefix))
            for file in files
            if not file.endswith(".part")
        ]
        yield from sorted(found)

    def delete(self, name: str) -> None:
        path = self._path(name)
        path.unlink(missing_ok=True)
        with suppress(OSError):  # the folder still has files
            path.parent.rmdir()


class AzureTarget:
    def __init__(self, container: ContainerClient) -> None:
        self._container = container

    @classmethod
    def of(cls, settings: BackupSettings) -> AzureTarget:
        account = settings.azure_account
        service = BlobServiceClient(
            account_url=settings.azure_endpoint or f"https://{account}.blob.core.windows.net",
            credential={
                "account_name": account,
                "account_key": settings.azure_key.get_secret_value(),
            },
        )
        container = service.get_container_client(settings.azure_container)
        with suppress(ResourceExistsError):
            container.create_container()
        return cls(container)

    def put(self, name: str, source: Path) -> None:
        with source.open("rb") as data:
            self._container.upload_blob(name, data, overwrite=True)

    def get(self, name: str, to: Path) -> None:
        with to.open("wb") as out:
            self._container.download_blob(name).readinto(out)

    def names(self, prefix: str) -> Iterator[str]:
        for blob in self._container.list_blobs(name_starts_with=f"{prefix.rstrip('/')}/"):
            yield str(blob.name)

    def delete(self, name: str) -> None:
        with suppress(ResourceNotFoundError):
            self._container.delete_blob(name)


def target_of(settings: BackupSettings) -> Target:
    return AzureTarget.of(settings) if settings.azure_account else FolderTarget(settings.folder)


@dataclass(frozen=True, slots=True)
class StoredFile:
    name: str
    size: int
    etag: str
    """Changes whenever the file is written again."""
    content_type: str


class Files(Protocol):
    """The object storage: resumes, recordings, reports, logos."""

    def list(self) -> Iterator[StoredFile]: ...
    def download(self, name: str, to: Path) -> bool:
        """False when the file is gone by now."""
        ...


class AzureFiles:
    def __init__(self, container: ContainerClient) -> None:
        self._container = container

    @classmethod
    def configured(cls) -> AzureFiles:
        settings = load_storage_settings()
        service = BlobServiceClient(
            account_url=settings.internal_endpoint,
            credential={
                "account_name": settings.azure_storage_account,
                "account_key": settings.azure_storage_key.get_secret_value(),
            },
        )
        return cls(service.get_container_client(settings.azure_storage_container))

    def list(self) -> Iterator[StoredFile]:
        for blob in self._container.list_blobs():
            yield StoredFile(
                str(blob.name),
                int(blob.size),
                str(blob.etag),
                blob.content_settings.content_type or "application/octet-stream",
            )

    def download(self, name: str, to: Path) -> bool:
        try:
            with to.open("wb") as out:
                self._container.download_blob(name).readinto(out)
        except ResourceNotFoundError:
            return False
        return True
