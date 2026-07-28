"""Content-addressed object storage with a filesystem-backed implementation."""

import hashlib
import os
import re
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from typing import Protocol


class UnsafeObjectKeyError(ValueError):
    """Raised when an object key could address data outside managed storage."""


class ObjectStorage(Protocol):
    """Minimal binary object storage interface used by the knowledge service."""

    def key_for(self, untrusted_filename: str, data: bytes) -> str: ...

    def put_bytes(self, untrusted_filename: str, data: bytes) -> str: ...

    def get_bytes(self, key: str) -> bytes: ...

    def exists(self, key: str) -> bool: ...

    def restore_bytes(self, key: str, data: bytes) -> None: ...

    def delete(self, key: str) -> None: ...


class LocalObjectStorage:
    """Store objects below a root using deterministic SHA-256-based keys."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def key_for(self, untrusted_filename: str, data: bytes) -> str:
        suffix = Path(untrusted_filename.replace("\\", "/")).suffix.lower()
        if not re.fullmatch(r"\.[a-z0-9]{1,10}", suffix):
            suffix = ""
        digest = hashlib.sha256(data).hexdigest()
        return f"objects/{digest[:2]}/{digest}{suffix}"

    def put_bytes(self, untrusted_filename: str, data: bytes) -> str:
        key = self.key_for(untrusted_filename, data)
        self.restore_bytes(key, data)
        return key

    def restore_bytes(self, key: str, data: bytes) -> None:
        path = self._safe_path(key)
        suffix = PurePosixPath(key).suffix
        digest = hashlib.sha256(data).hexdigest()
        expected_key = f"objects/{digest[:2]}/{digest}{suffix}"
        if key != expected_key:
            raise UnsafeObjectKeyError("object_key_content_mismatch")
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path: Path | None = None
        try:
            with NamedTemporaryFile(
                dir=path.parent,
                prefix=f".{path.name}.",
                suffix=".tmp",
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)
                temporary_file.write(data)
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            temporary_path.replace(path)
        except BaseException:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
            raise

    def get_bytes(self, key: str) -> bytes:
        return self._safe_path(key).read_bytes()

    def exists(self, key: str) -> bool:
        return self._safe_path(key).is_file()

    def delete(self, key: str) -> None:
        path = self._safe_path(key)
        try:
            path.unlink()
        except FileNotFoundError:
            return

    def _safe_path(self, key: str) -> Path:
        if "\\" in key:
            raise UnsafeObjectKeyError("unsafe_object_key")
        pure_key = PurePosixPath(key)
        if (
            pure_key.is_absolute()
            or not pure_key.parts
            or pure_key.parts[0] != "objects"
            or any(part in {"", ".", ".."} for part in pure_key.parts)
        ):
            raise UnsafeObjectKeyError("unsafe_object_key")
        path = (self.root / Path(*pure_key.parts)).resolve()
        if not path.is_relative_to(self.root):
            raise UnsafeObjectKeyError("unsafe_object_key")
        return path
