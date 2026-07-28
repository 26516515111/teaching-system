"""S3-compatible object storage provider for production deployment."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Literal

from teaching_learning.providers.storage import ObjectStorage, UnsafeObjectKeyError

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client
    from mypy_boto3_s3.type_defs import PutObjectOutputTypeDef
else:  # pragma: no cover - import guarded for type-only consumers
    S3Client = object
    PutObjectOutputTypeDef = object

try:
    from botocore.exceptions import ClientError as _ClientError
except ImportError:  # pragma: no cover - botocore is a hard runtime dependency

    class _ClientError(Exception):  # type: ignore[no-redef]
        """Fallback used only when botocore is unavailable at import time."""


_SSE_AES256: Literal["AES256"] = "AES256"
_SUFFIX_PATTERN = re.compile(r"\.[a-z0-9]{1,10}")


class S3ConfigurationError(RuntimeError):
    """Raised when S3 storage is missing required configuration."""


class S3StorageError(RuntimeError):
    """Raised for unexpected failures returned by the S3-compatible service."""


def _is_not_found_error(error: Exception) -> bool:
    """Return True if the botocore error indicates a missing key/bucket."""

    response = getattr(error, "response", None) or {}
    error_code = str(response.get("Error", {}).get("Code", ""))
    status_code = response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
    return error_code in {"404", "NoSuchKey", "NoSuchBucket"} or status_code == 404


def _safe_object_key(key: str) -> str:
    """Validate the same key contract enforced by LocalObjectStorage."""

    if "\\" in key or not key:
        raise UnsafeObjectKeyError("unsafe_object_key")
    pure_key = PurePosixPath(key)
    if (
        pure_key.is_absolute()
        or not pure_key.parts
        or pure_key.parts[0] != "objects"
        or any(part in {"", ".", ".."} for part in pure_key.parts)
    ):
        raise UnsafeObjectKeyError("unsafe_object_key")
    return key


def _key_for_content(untrusted_filename: str, data: bytes) -> str:
    suffix = Path(untrusted_filename.replace("\\", "/")).suffix.lower()
    if not _SUFFIX_PATTERN.fullmatch(suffix):
        suffix = ""
    digest = hashlib.sha256(data).hexdigest()
    return f"objects/{digest[:2]}/{digest}{suffix}"


class S3ObjectStorage(ObjectStorage):
    """Content-addressed object storage backed by an S3-compatible service.

    The provider is intentionally protocol-compatible with
    :class:`teaching_learning.providers.storage.LocalObjectStorage` so that the
    ingestion and document services can be wired without changes. Operations
    are idempotent: writing the same content twice resolves to the same key,
    ``delete`` on a missing key is silently successful, and ``restore_bytes``
    allows the post-commit recovery path used by the document service.
    """

    def __init__(
        self,
        *,
        endpoint_url: str | None,
        bucket: str,
        access_key_id: str | None,
        secret_access_key: str | None,
        region: str | None = None,
        use_tls: bool = True,
        use_path_style: bool = False,
        connect_timeout_seconds: float = 5.0,
        read_timeout_seconds: float = 30.0,
        max_pool_connections: int = 50,
        client: S3Client | None = None,
    ) -> None:
        if not bucket or not bucket.strip():
            raise S3ConfigurationError("storage_s3_bucket_required")
        if not access_key_id or not secret_access_key:
            raise S3ConfigurationError("storage_s3_credentials_required")
        if connect_timeout_seconds <= 0 or read_timeout_seconds <= 0:
            raise S3ConfigurationError("invalid_storage_s3_timeouts")
        if max_pool_connections <= 0:
            raise S3ConfigurationError("invalid_storage_s3_pool_size")
        self._bucket = bucket
        self._owns_client = client is None
        self._client = client or self._build_client(
            endpoint_url=endpoint_url,
            access_key_id=access_key_id,
            secret_access_key=secret_access_key,
            region=region,
            use_tls=use_tls,
            use_path_style=use_path_style,
            connect_timeout_seconds=connect_timeout_seconds,
            read_timeout_seconds=read_timeout_seconds,
            max_pool_connections=max_pool_connections,
        )

    @staticmethod
    def _build_client(
        *,
        endpoint_url: str | None,
        access_key_id: str,
        secret_access_key: str,
        region: str | None,
        use_tls: bool,
        use_path_style: bool,
        connect_timeout_seconds: float,
        read_timeout_seconds: float,
        max_pool_connections: int,
    ) -> S3Client:
        import boto3
        from botocore.config import Config

        if endpoint_url:
            scheme = endpoint_url.split("://", 1)[0].lower()
            if scheme not in {"http", "https"}:
                raise S3ConfigurationError("storage_s3_endpoint_url_invalid")
            if use_tls and scheme != "https":
                raise S3ConfigurationError("storage_s3_endpoint_url_must_use_https")
        config = Config(
            connect_timeout=int(connect_timeout_seconds),
            read_timeout=int(read_timeout_seconds),
            max_pool_connections=int(max_pool_connections),
            s3={"addressing_style": "path" if use_path_style else "auto"},
            retries={"max_attempts": 0, "mode": "standard"},
        )
        return boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
            region_name=region or "us-east-1",
            config=config,
        )

    def ensure_bucket(self) -> None:
        """Create the configured bucket if it does not exist (MinIO/test use)."""

        try:
            self._client.head_bucket(Bucket=self._bucket)
            return
        except _ClientError as error:
            if not _is_not_found_error(error):
                raise S3StorageError("storage_s3_head_bucket_failed") from error
        self._client.create_bucket(Bucket=self._bucket)

    def key_for(self, untrusted_filename: str, data: bytes) -> str:
        return _key_for_content(untrusted_filename, data)

    def put_bytes(self, untrusted_filename: str, data: bytes) -> str:
        key = _key_for_content(untrusted_filename, data)
        self.restore_bytes(key, data)
        return key

    def restore_bytes(self, key: str, data: bytes) -> None:
        safe_key = _safe_object_key(key)
        digest = hashlib.sha256(data).hexdigest()
        suffix = PurePosixPath(safe_key).suffix
        expected_key = f"objects/{digest[:2]}/{digest}{suffix}"
        if safe_key != expected_key:
            raise UnsafeObjectKeyError("object_key_content_mismatch")
        self._client.put_object(
            Bucket=self._bucket,
            Key=safe_key,
            Body=data,
            ServerSideEncryption=_SSE_AES256,
            ContentType="application/octet-stream",
        )

    def get_bytes(self, key: str) -> bytes:
        safe_key = _safe_object_key(key)
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=safe_key)
        except _ClientError as error:
            if _is_not_found_error(error):
                raise FileNotFoundError(safe_key)
            raise S3StorageError("storage_s3_get_failed") from error
        body = response["Body"].read()
        return body

    def exists(self, key: str) -> bool:
        safe_key = _safe_object_key(key)
        try:
            self._client.head_object(Bucket=self._bucket, Key=safe_key)
            return True
        except _ClientError as error:
            if _is_not_found_error(error):
                return False
            raise S3StorageError("storage_s3_head_failed") from error

    def delete(self, key: str) -> None:
        safe_key = _safe_object_key(key)
        try:
            self._client.delete_object(Bucket=self._bucket, Key=safe_key)
        except _ClientError as error:
            if _is_not_found_error(error):
                return
            raise S3StorageError("storage_s3_delete_failed") from error

    def close(self) -> None:
        if self._owns_client and self._client is not None:
            self._client.close()


__all__ = [
    "S3ConfigurationError",
    "S3ObjectStorage",
    "S3StorageError",
]
