"""Phase 24 encrypted private object storage adapter (local Fernet + S3 boundary)."""

from __future__ import annotations

import hashlib
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from server.security_crypto import decrypt_bytes, encrypt_bytes, get_fernet
from server.security_models import EncryptedObject, StorageAccessAudit

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ENCRYPTED_DIR = ROOT / "data" / "encrypted-objects"


class StorageAdapter(Protocol):
    backend_name: str

    def put_bytes(self, storage_key: str, data: bytes) -> None: ...
    def get_bytes(self, storage_key: str) -> bytes: ...
    def delete_key(self, storage_key: str) -> bool: ...


class EncryptedLocalStorage:
    """Workspace-isolated Fernet-encrypted local object store. Fails closed if key missing."""

    backend_name = "encrypted_local"

    def __init__(self, base_dir: Path | None = None):
        env_dir = os.getenv("ENCRYPTED_STORAGE_DIR", "").strip()
        self.base_dir = Path(env_dir) if env_dir else (base_dir or DEFAULT_ENCRYPTED_DIR)

    def _safe_path(self, storage_key: str) -> Path:
        normalized = Path(storage_key)
        if normalized.is_absolute() or ".." in normalized.parts:
            raise ValueError("Invalid storage key.")
        target = (self.base_dir / normalized).resolve()
        root = self.base_dir.resolve()
        if root not in target.parents and target != root:
            raise ValueError("Storage key escapes storage root.")
        return target

    def put_bytes(self, storage_key: str, data: bytes) -> None:
        # Fail closed if key missing before writing anything
        get_fernet()
        enc = encrypt_bytes(data)
        target = self._safe_path(storage_key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(enc)

    def get_bytes(self, storage_key: str) -> bytes:
        target = self._safe_path(storage_key)
        if not target.is_file():
            raise FileNotFoundError("Encrypted object not found.")
        return decrypt_bytes(target.read_bytes())

    def delete_key(self, storage_key: str) -> bool:
        target = self._safe_path(storage_key)
        if not target.is_file():
            return False
        target.unlink()
        return True


class S3StorageBoundary:
    """Provider-blocked boundary for future S3-compatible encrypted object storage."""

    backend_name = "s3_compatible"

    def put_bytes(self, storage_key: str, data: bytes) -> None:
        raise RuntimeError("S3 storage provider is not configured (PROVIDER_BLOCKED).")

    def get_bytes(self, storage_key: str) -> bytes:
        raise RuntimeError("S3 storage provider is not configured (PROVIDER_BLOCKED).")

    def delete_key(self, storage_key: str) -> bool:
        raise RuntimeError("S3 storage provider is not configured (PROVIDER_BLOCKED).")


def store_encrypted_object(
    db: Session,
    *,
    workspace_id: UUID,
    object_kind: str,
    object_ref: str,
    data: bytes,
    content_type: str = "application/octet-stream",
    retention_days: int | None = 30,
    actor_id: UUID | None = None,
    adapter: StorageAdapter | None = None,
) -> EncryptedObject:
    store = adapter or EncryptedLocalStorage()
    obj_id = uuid4()
    storage_key = f"{workspace_id}/{object_kind}/{obj_id}.enc"
    sha256_hex = hashlib.sha256(data).hexdigest()
    store.put_bytes(storage_key, data)
    expires_at = (
        datetime.now(timezone.utc) + timedelta(days=retention_days)
        if retention_days is not None and retention_days > 0
        else None
    )
    row = EncryptedObject(
        workspace_id=workspace_id,
        id=obj_id,
        object_kind=object_kind,
        object_ref=object_ref,
        storage_backend=store.backend_name,
        storage_key=storage_key,
        key_version="v1",
        sha256_hex=sha256_hex,
        size_bytes=len(data),
        content_type=content_type,
        retention_expires_at=expires_at,
    )
    db.add(row)
    db.add(StorageAccessAudit(
        workspace_id=workspace_id, object_id=obj_id, actor_id=actor_id,
        action="write", allowed=True, reason="encrypted_store",
    ))
    return row


def read_encrypted_object(
    db: Session,
    row: EncryptedObject,
    *,
    actor_id: UUID | None = None,
    adapter: StorageAdapter | None = None,
) -> bytes:
    if row.deleted_at is not None:
        db.add(StorageAccessAudit(
            workspace_id=row.workspace_id, object_id=row.id, actor_id=actor_id,
            action="read", allowed=False, reason="deleted_by_retention",
        ))
        raise FileNotFoundError("Object has been deleted.")
    store = adapter or EncryptedLocalStorage()
    data = store.get_bytes(row.storage_key)
    if hashlib.sha256(data).hexdigest() != row.sha256_hex:
        db.add(StorageAccessAudit(
            workspace_id=row.workspace_id, object_id=row.id, actor_id=actor_id,
            action="read", allowed=False, reason="integrity_mismatch",
        ))
        raise ValueError("Object integrity verification failed.")
    db.add(StorageAccessAudit(
        workspace_id=row.workspace_id, object_id=row.id, actor_id=actor_id,
        action="read", allowed=True, reason="authorized_read",
    ))
    return data


def dry_run_legacy_media_scan(legacy_dir: Path | None = None) -> dict:
    """Read-only inventory of legacy unencrypted media files. Never mutates or migrates files."""
    target = legacy_dir or (ROOT / "data" / "employee-calls")
    if not target.is_dir():
        return {"dry_run": True, "directory": str(target), "exists": False, "file_count": 0, "total_bytes": 0, "extensions": {}}
    count = 0
    total = 0
    exts: dict[str, int] = {}
    for p in target.rglob("*"):
        if p.is_file():
            count += 1
            try:
                total += p.stat().st_size
            except OSError:
                pass
            ext = p.suffix.lower() or "(none)"
            exts[ext] = exts.get(ext, 0) + 1
    return {
        "dry_run": True,
        "directory": str(target),
        "exists": True,
        "file_count": count,
        "total_bytes": total,
        "extensions": exts,
        "note": "Dry-run only. No existing recordings were modified or migrated.",
    }
