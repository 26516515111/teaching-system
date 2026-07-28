import hashlib
from pathlib import Path

import pytest

from teaching_learning.providers import storage as storage_module
from teaching_learning.providers.storage import LocalObjectStorage, UnsafeObjectKeyError


def test_local_storage_ignores_untrusted_filename(tmp_path: Path) -> None:
    storage = LocalObjectStorage(tmp_path)

    key = storage.put_bytes("../../secret.txt", b"lesson")

    digest = hashlib.sha256(b"lesson").hexdigest()
    assert key == f"objects/{digest[:2]}/{digest}.txt"
    assert (tmp_path / key).read_bytes() == b"lesson"
    assert not (tmp_path.parent / "secret.txt").exists()


def test_local_storage_uses_deterministic_content_addressed_keys(
    tmp_path: Path,
) -> None:
    storage = LocalObjectStorage(tmp_path)

    first = storage.put_bytes("first.PDF", b"same bytes")
    second = storage.put_bytes("nested/renamed.pdf", b"same bytes")

    assert first == second
    assert first.endswith(".pdf")


def test_failed_replacement_preserves_existing_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage = LocalObjectStorage(tmp_path)
    key = storage.put_bytes("lesson.txt", b"trusted lesson")

    def fail_replace(source: Path, destination: Path) -> None:
        raise OSError("simulated replacement failure")

    monkeypatch.setattr(Path, "replace", fail_replace)

    with pytest.raises(OSError, match="simulated replacement failure"):
        storage.put_bytes("lesson.txt", b"trusted lesson")

    assert storage.get_bytes(key) == b"trusted lesson"
    assert list(tmp_path.rglob("*.tmp")) == []


def test_failed_temporary_write_is_cleaned_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_named_temporary_file = storage_module.NamedTemporaryFile

    class FailingWriteTemporaryFile:
        def __init__(self, *args: object, **kwargs: object) -> None:
            self.wrapped = real_named_temporary_file(*args, **kwargs)

        def __enter__(self) -> "FailingWriteTemporaryFile":
            self.wrapped.__enter__()
            return self

        def __exit__(self, *args: object) -> None:
            self.wrapped.__exit__(*args)

        @property
        def name(self) -> str:
            return self.wrapped.name

        def write(self, data: bytes) -> None:
            self.wrapped.write(data[:1])
            raise OSError("simulated write failure")

    monkeypatch.setattr(storage_module, "NamedTemporaryFile", FailingWriteTemporaryFile)
    storage = LocalObjectStorage(tmp_path)

    with pytest.raises(OSError, match="simulated write failure"):
        storage.put_bytes("lesson.txt", b"trusted lesson")

    assert list(tmp_path.rglob("*.tmp")) == []


@pytest.mark.parametrize("key", ["../secret.txt", "objects/../../secret.txt", "/tmp/x"])
def test_retrieval_and_deletion_reject_traversal_keys(tmp_path: Path, key: str) -> None:
    storage = LocalObjectStorage(tmp_path)

    with pytest.raises(UnsafeObjectKeyError):
        storage.get_bytes(key)
    with pytest.raises(UnsafeObjectKeyError):
        storage.delete(key)
