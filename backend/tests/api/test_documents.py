import hashlib
import io
import threading
import zipfile
from collections.abc import AsyncIterator, Iterator
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from teaching_learning.config import get_settings
from teaching_learning.db import get_engine
from teaching_learning.knowledge import service as knowledge_service
from teaching_learning.knowledge.models import Document, DocumentState
from teaching_learning.knowledge.router import get_object_storage
from teaching_learning.main import app
from teaching_learning.providers.storage import LocalObjectStorage
from tests.factories import create_course, register_and_login
from tests.support import ApiActors, CourseDto

CONTENT_TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
OOXML_MAIN_TYPES = {
    "word/document.xml": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document."
        "main+xml"
    ),
    "ppt/presentation.xml": (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation."
        "main+xml"
    ),
}


def ooxml_bytes(member: str, content: bytes = b"<xml />") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        content_type = OOXML_MAIN_TYPES[member]
        archive.writestr(
            "[Content_Types].xml",
            (
                f'<Types xmlns="{CONTENT_TYPES}">'
                f'<Override PartName="/{member}" ContentType="{content_type}" />'
                "</Types>"
            ).encode(),
        )
        archive.writestr(member, content)
    return buffer.getvalue()


def expected_object_key(filename: str, content: bytes) -> str:
    digest = hashlib.sha256(content).hexdigest()
    return f"objects/{digest[:2]}/{digest}{Path(filename).suffix.lower()}"


@pytest_asyncio.fixture(autouse=True)
async def clean_document_tables() -> AsyncIterator[None]:
    async def truncate_if_migrated() -> None:
        async with get_engine().begin() as connection:
            documents_ready = await connection.scalar(
                text("SELECT to_regclass('public.documents') IS NOT NULL")
            )
            if documents_ready:
                await connection.execute(
                    text(
                        "TRUNCATE TABLE documents, course_memberships, courses, "
                        "refresh_tokens, users CASCADE"
                    )
                )

    await truncate_if_migrated()
    yield
    await truncate_if_migrated()


@pytest.fixture
def document_storage(tmp_path: Path) -> LocalObjectStorage:
    return LocalObjectStorage(tmp_path)


@pytest.fixture
def api(document_storage: LocalObjectStorage) -> Iterator[ApiActors]:
    app.dependency_overrides[get_object_storage] = lambda: document_storage
    with ExitStack() as stack:
        teacher = stack.enter_context(TestClient(app))
        other_teacher = stack.enter_context(TestClient(app))
        student = stack.enter_context(TestClient(app))
        other_student = stack.enter_context(TestClient(app))
        register_and_login(teacher, role="teacher", identity="document_teacher")
        register_and_login(
            other_teacher, role="teacher", identity="other_document_teacher"
        )
        register_and_login(student, identity="document_student")
        register_and_login(other_student, identity="other_document_student")
        try:
            yield ApiActors(
                teacher=teacher,
                other_teacher=other_teacher,
                student=student,
                other_student=other_student,
            )
        finally:
            app.dependency_overrides.pop(get_object_storage, None)


@pytest.fixture
def course(api: ApiActors) -> CourseDto:
    return create_course(api.teacher)


@pytest.mark.parametrize(
    ("filename", "content", "mime"),
    [
        ("lesson.pdf", b"%PDF-1.7\n%%EOF\n", "application/pdf"),
        (
            "lesson.docx",
            ooxml_bytes("word/document.xml"),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        (
            "lesson.pptx",
            ooxml_bytes("ppt/presentation.xml"),
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ),
        ("lesson.txt", "plain lesson".encode(), "text/plain"),
        ("lesson.md", "# Lesson".encode(), "text/markdown"),
    ],
)
def test_owner_teacher_uploads_supported_document_as_pending(
    api: ApiActors,
    course: CourseDto,
    filename: str,
    content: bytes,
    mime: str,
) -> None:
    response = api.teacher.post(
        f"/api/courses/{course.id}/documents",
        files={"file": (filename, content, mime)},
    )

    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["course_id"] == str(course.id)
    assert payload["original_filename"] == filename
    assert payload["mime_type"] == mime
    assert payload["state"] == "pending"
    assert payload["error_summary"] is None
    assert "storage_key" not in payload
    assert "path" not in payload


def test_untrusted_original_filename_is_metadata_not_storage_placement(
    api: ApiActors, course: CourseDto
) -> None:
    content = b"safe lesson"

    response = api.teacher.post(
        f"/api/courses/{course.id}/documents",
        files={"file": ("../../private.txt", content, "text/plain")},
    )

    assert response.status_code == 201, response.text
    assert response.json()["original_filename"] == "../../private.txt"
    assert "objects/" not in response.text
    assert str(get_settings().storage_root.resolve()) not in response.text


def test_student_and_non_owner_teacher_cannot_upload(
    api: ApiActors, course: CourseDto
) -> None:
    joined = api.student.post(
        "/api/courses/join", json={"invite_code": course.invite_code}
    )
    assert joined.status_code == 201

    for actor in (api.student, api.other_teacher):
        response = actor.post(
            f"/api/courses/{course.id}/documents",
            files={"file": ("notes.txt", b"content", "text/plain")},
        )
        assert response.status_code == 403


def test_document_upload_requires_matching_csrf(
    api: ApiActors, course: CourseDto
) -> None:
    csrf = api.teacher.headers.pop("X-CSRF-Token")

    response = api.teacher.post(
        f"/api/courses/{course.id}/documents",
        files={"file": ("notes.txt", b"content", "text/plain")},
    )

    assert response.status_code == 403
    api.teacher.headers["X-CSRF-Token"] = csrf


@pytest.mark.parametrize(
    ("filename", "content", "mime"),
    [
        ("notes.pdf", b"not a pdf", "application/pdf"),
        ("notes.txt", b"%PDF-1.7\n", "application/pdf"),
        ("notes.exe", b"plain text", "text/plain"),
        ("notes.txt", b"binary\x00data", "text/plain"),
        (
            "notes.docx",
            ooxml_bytes("ppt/presentation.xml"),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
    ],
)
def test_upload_rejects_extension_mime_or_signature_mismatch(
    api: ApiActors,
    course: CourseDto,
    filename: str,
    content: bytes,
    mime: str,
) -> None:
    response = api.teacher.post(
        f"/api/courses/{course.id}/documents",
        files={"file": (filename, content, mime)},
    )

    assert response.status_code == 422


def test_upload_rejects_content_over_configured_limit(
    api: ApiActors, course: CourseDto, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "max_upload_bytes", 4)

    response = api.teacher.post(
        f"/api/courses/{course.id}/documents",
        files={"file": ("notes.txt", b"12345", "text/plain")},
    )

    assert response.status_code == 422


def test_request_body_is_bounded_before_multipart_parsing(
    api: ApiActors, course: CourseDto, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "max_upload_bytes", 4)

    response = api.teacher.post(
        f"/api/courses/{course.id}/documents",
        files={"file": ("notes.txt", b"x" * (70 * 1024), "text/plain")},
    )

    assert response.status_code == 413


def test_docx_upload_rejects_forged_package_type(
    api: ApiActors, course: CourseDto
) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", b"<Types />")
        archive.writestr("word/document.xml", b"<xml />")

    response = api.teacher.post(
        f"/api/courses/{course.id}/documents",
        files={
            "file": (
                "lesson.docx",
                buffer.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )

    assert response.status_code == 422


def test_docx_upload_rejects_duplicate_package_members(
    api: ApiActors, course: CourseDto
) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            (
                f'<Types xmlns="{CONTENT_TYPES}">'
                '<Override PartName="/word/document.xml" '
                f'ContentType="{OOXML_MAIN_TYPES["word/document.xml"]}" />'
                "</Types>"
            ).encode(),
        )
        archive.writestr("word/document.xml", b"<first />")
        with pytest.warns(UserWarning, match="Duplicate name"):
            archive.writestr("word/document.xml", b"<second />")

    response = api.teacher.post(
        f"/api/courses/{course.id}/documents",
        files={
            "file": (
                "lesson.docx",
                buffer.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    ("setting", "limit", "members"),
    [
        (
            "max_ooxml_members",
            2,
            {
                "[Content_Types].xml": b"<Types />",
                "word/document.xml": b"<xml />",
                "word/styles.xml": b"<styles />",
            },
        ),
        (
            "max_ooxml_uncompressed_bytes",
            12,
            {
                "[Content_Types].xml": b"<Types />",
                "word/document.xml": b"x" * 13,
            },
        ),
    ],
)
def test_docx_upload_rejects_configured_zip_limits(
    api: ApiActors,
    course: CourseDto,
    monkeypatch: pytest.MonkeyPatch,
    setting: str,
    limit: int,
    members: dict[str, bytes],
) -> None:
    monkeypatch.setattr(get_settings(), setting, limit)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, value in members.items():
            archive.writestr(name, value)

    response = api.teacher.post(
        f"/api/courses/{course.id}/documents",
        files={
            "file": (
                "lesson.docx",
                buffer.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )

    assert response.status_code == 422


def test_docx_upload_rejects_unsafe_member_paths(
    api: ApiActors, course: CourseDto
) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", b"<Types />")
        archive.writestr("word/document.xml", b"<xml />")
        archive.writestr("C:/outside.txt", b"unsafe")

    response = api.teacher.post(
        f"/api/courses/{course.id}/documents",
        files={
            "file": (
                "lesson.docx",
                buffer.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )

    assert response.status_code == 422


def test_pending_document_is_visible_to_owner_but_not_student_member(
    api: ApiActors, course: CourseDto
) -> None:
    joined = api.student.post(
        "/api/courses/join", json={"invite_code": course.invite_code}
    )
    assert joined.status_code == 201
    uploaded = api.teacher.post(
        f"/api/courses/{course.id}/documents",
        files={"file": ("notes.txt", b"content", "text/plain")},
    )
    assert uploaded.status_code == 201

    owner_list = api.teacher.get(f"/api/courses/{course.id}/documents")
    student_list = api.student.get(f"/api/courses/{course.id}/documents")

    assert [item["id"] for item in owner_list.json()] == [uploaded.json()["id"]]
    assert student_list.status_code == 200
    assert student_list.json() == []


async def test_student_member_sees_ready_documents_only(
    api: ApiActors, course: CourseDto
) -> None:
    joined = api.student.post(
        "/api/courses/join", json={"invite_code": course.invite_code}
    )
    assert joined.status_code == 201
    uploaded = api.teacher.post(
        f"/api/courses/{course.id}/documents",
        files={"file": ("notes.txt", b"content", "text/plain")},
    )
    assert uploaded.status_code == 201
    async with get_engine().begin() as connection:
        await connection.execute(
            text("UPDATE documents SET state = :state WHERE id = :document_id"),
            {
                "state": DocumentState.READY.value,
                "document_id": uploaded.json()["id"],
            },
        )

    response = api.student.get(f"/api/courses/{course.id}/documents")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [uploaded.json()["id"]]


def test_owner_can_delete_document_but_other_teacher_cannot(
    api: ApiActors, course: CourseDto
) -> None:
    uploaded = api.teacher.post(
        f"/api/courses/{course.id}/documents",
        files={"file": ("notes.txt", b"content", "text/plain")},
    )
    assert uploaded.status_code == 201
    document_id = uploaded.json()["id"]

    denied = api.other_teacher.delete(
        f"/api/courses/{course.id}/documents/{document_id}"
    )
    deleted = api.teacher.delete(f"/api/courses/{course.id}/documents/{document_id}")

    assert denied.status_code == 403
    assert deleted.status_code == 204
    assert api.teacher.get(f"/api/courses/{course.id}/documents").json() == []


def test_shared_object_is_deleted_only_after_last_document_reference(
    api: ApiActors, course: CourseDto, tmp_path: Path
) -> None:
    content = b"shared lesson"
    first = api.teacher.post(
        f"/api/courses/{course.id}/documents",
        files={"file": ("first.txt", content, "text/plain")},
    )
    second = api.teacher.post(
        f"/api/courses/{course.id}/documents",
        files={"file": ("second.txt", content, "text/plain")},
    )
    assert first.status_code == 201
    assert second.status_code == 201
    digest = hashlib.sha256(content).hexdigest()
    object_path = tmp_path / "objects" / digest[:2] / f"{digest}.txt"
    assert object_path.read_bytes() == content

    deleted_first = api.teacher.delete(
        f"/api/courses/{course.id}/documents/{first.json()['id']}"
    )
    assert deleted_first.status_code == 204
    assert object_path.read_bytes() == content

    deleted_second = api.teacher.delete(
        f"/api/courses/{course.id}/documents/{second.json()['id']}"
    )
    assert deleted_second.status_code == 204
    assert not object_path.exists()


def test_upload_commit_failure_removes_unreferenced_object(
    api: ApiActors,
    course: CourseDto,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_commit = AsyncSession.commit

    async def fail_document_insert(self: AsyncSession) -> None:
        if any(isinstance(item, Document) for item in self.new):
            raise RuntimeError("simulated document insert failure")
        await real_commit(self)

    monkeypatch.setattr(AsyncSession, "commit", fail_document_insert)

    with pytest.raises(RuntimeError, match="simulated document insert failure"):
        api.teacher.post(
            f"/api/courses/{course.id}/documents",
            files={"file": ("notes.txt", b"orphan candidate", "text/plain")},
        )

    assert list((tmp_path / "objects").rglob("*.*")) == []
    assert api.teacher.get(f"/api/courses/{course.id}/documents").json() == []


def test_write_then_raise_removes_new_unreferenced_object(
    api: ApiActors,
    course: CourseDto,
    document_storage: LocalObjectStorage,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    content = b"ambiguous new write"
    real_put = document_storage.put_bytes

    def write_then_raise(filename: str, data: bytes) -> str:
        real_put(filename, data)
        raise OSError("simulated ambiguous object write")

    monkeypatch.setattr(document_storage, "put_bytes", write_then_raise)

    with pytest.raises(OSError, match="simulated ambiguous object write"):
        api.teacher.post(
            f"/api/courses/{course.id}/documents",
            files={"file": ("notes.txt", content, "text/plain")},
        )

    assert list((tmp_path / "objects").rglob("*.*")) == []
    assert api.teacher.get(f"/api/courses/{course.id}/documents").json() == []


def test_write_then_raise_preserves_preexisting_shared_object(
    api: ApiActors,
    course: CourseDto,
    document_storage: LocalObjectStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    content = b"preexisting shared write"
    first = api.teacher.post(
        f"/api/courses/{course.id}/documents",
        files={"file": ("first.txt", content, "text/plain")},
    )
    assert first.status_code == 201
    key = expected_object_key("first.txt", content)
    real_put = document_storage.put_bytes

    def write_then_raise(filename: str, data: bytes) -> str:
        real_put(filename, data)
        raise OSError("simulated ambiguous shared write")

    monkeypatch.setattr(document_storage, "put_bytes", write_then_raise)

    with pytest.raises(OSError, match="simulated ambiguous shared write"):
        api.teacher.post(
            f"/api/courses/{course.id}/documents",
            files={"file": ("second.txt", content, "text/plain")},
        )

    assert document_storage.get_bytes(key) == content
    listed = api.teacher.get(f"/api/courses/{course.id}/documents").json()
    assert [item["id"] for item in listed] == [first.json()["id"]]


def test_mismatched_returned_key_removes_new_unreferenced_object(
    api: ApiActors,
    course: CourseDto,
    document_storage: LocalObjectStorage,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    content = b"mismatched key write"
    real_put = document_storage.put_bytes

    def write_then_return_wrong_key(filename: str, data: bytes) -> str:
        real_put(filename, data)
        return "objects/00/not-the-content-key.txt"

    monkeypatch.setattr(document_storage, "put_bytes", write_then_return_wrong_key)

    with pytest.raises(RuntimeError, match="object_storage_key_changed"):
        api.teacher.post(
            f"/api/courses/{course.id}/documents",
            files={"file": ("notes.txt", content, "text/plain")},
        )

    assert list((tmp_path / "objects").rglob("*.*")) == []
    assert api.teacher.get(f"/api/courses/{course.id}/documents").json() == []


def test_storage_delete_failure_restores_object_and_keeps_document(
    api: ApiActors,
    course: CourseDto,
    document_storage: LocalObjectStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    content = b"recoverable lesson"
    uploaded = api.teacher.post(
        f"/api/courses/{course.id}/documents",
        files={"file": ("notes.txt", content, "text/plain")},
    )
    assert uploaded.status_code == 201
    key = expected_object_key("notes.txt", content)
    real_delete = document_storage.delete

    def delete_then_fail(storage_key: str) -> None:
        real_delete(storage_key)
        raise OSError("simulated storage deletion failure")

    monkeypatch.setattr(document_storage, "delete", delete_then_fail)

    with pytest.raises(OSError, match="simulated storage deletion failure"):
        api.teacher.delete(
            f"/api/courses/{course.id}/documents/{uploaded.json()['id']}"
        )

    listed = api.teacher.get(f"/api/courses/{course.id}/documents").json()
    assert [item["id"] for item in listed] == [uploaded.json()["id"]]
    assert document_storage.get_bytes(key) == content


def test_delete_commit_failure_restores_exact_object_and_document(
    api: ApiActors,
    course: CourseDto,
    document_storage: LocalObjectStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    content = b"commit recovery lesson"
    uploaded = api.teacher.post(
        f"/api/courses/{course.id}/documents",
        files={"file": ("notes.txt", content, "text/plain")},
    )
    assert uploaded.status_code == 201
    key = expected_object_key("notes.txt", content)
    real_commit = AsyncSession.commit
    real_delete = document_storage.delete
    delete_calls = 0

    async def fail_document_delete(self: AsyncSession) -> None:
        if any(isinstance(item, Document) for item in self.deleted):
            raise RuntimeError("simulated document delete commit failure")
        await real_commit(self)

    def count_delete(storage_key: str) -> None:
        nonlocal delete_calls
        delete_calls += 1
        real_delete(storage_key)

    monkeypatch.setattr(AsyncSession, "commit", fail_document_delete)
    monkeypatch.setattr(document_storage, "delete", count_delete)

    with pytest.raises(RuntimeError, match="simulated document delete commit failure"):
        api.teacher.delete(
            f"/api/courses/{course.id}/documents/{uploaded.json()['id']}"
        )

    assert delete_calls == 1
    listed = api.teacher.get(f"/api/courses/{course.id}/documents").json()
    assert [item["id"] for item in listed] == [uploaded.json()["id"]]
    assert document_storage.get_bytes(key) == content


def test_same_key_upload_and_delete_interleaving_keeps_referenced_object(
    api: ApiActors,
    course: CourseDto,
    document_storage: LocalObjectStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    content = b"concurrent shared lesson"
    first = api.teacher.post(
        f"/api/courses/{course.id}/documents",
        files={"file": ("first.txt", content, "text/plain")},
    )
    assert first.status_code == 201
    key = expected_object_key("first.txt", content)
    real_put = document_storage.put_bytes
    real_delete = document_storage.delete
    upload_stored = threading.Event()
    release_upload = threading.Event()
    delete_lock_requested = threading.Event()
    delete_lock_acquired = threading.Event()
    delete_attempted = threading.Event()
    upload_result: list[object] = []
    delete_result: list[object] = []

    def blocking_put(filename: str, data: bytes) -> str:
        storage_key = real_put(filename, data)
        upload_stored.set()
        if not release_upload.wait(10):
            raise TimeoutError("test did not release blocked upload")
        return storage_key

    def track_delete(storage_key: str) -> None:
        delete_attempted.set()
        real_delete(storage_key)

    real_lock_storage_key = knowledge_service._lock_storage_key

    async def track_lock_request(session: AsyncSession, storage_key: str) -> None:
        is_waiting_delete = upload_stored.is_set()
        if is_waiting_delete:
            delete_lock_requested.set()
        await real_lock_storage_key(session, storage_key)
        if is_waiting_delete:
            delete_lock_acquired.set()

    def login_existing_teacher(client: TestClient) -> None:
        response = client.post(
            "/api/auth/login",
            json={
                "login": "user_document_teacher",
                "password": "Correct-Horse-42",
            },
        )
        assert response.status_code == 204
        csrf_token = client.cookies.get("csrf_token")
        assert csrf_token is not None
        client.headers["X-CSRF-Token"] = csrf_token

    def upload_second(client: TestClient) -> None:
        try:
            upload_result.append(
                client.post(
                    f"/api/courses/{course.id}/documents",
                    files={"file": ("second.txt", content, "text/plain")},
                )
            )
        except BaseException as error:
            upload_result.append(error)

    def delete_first(client: TestClient) -> None:
        try:
            delete_result.append(
                client.delete(
                    f"/api/courses/{course.id}/documents/{first.json()['id']}"
                )
            )
        except BaseException as error:
            delete_result.append(error)

    monkeypatch.setattr(document_storage, "put_bytes", blocking_put)
    monkeypatch.setattr(document_storage, "delete", track_delete)
    monkeypatch.setattr(knowledge_service, "_lock_storage_key", track_lock_request)
    with TestClient(app) as upload_client, TestClient(app) as delete_client:
        login_existing_teacher(upload_client)
        login_existing_teacher(delete_client)
        upload_thread = threading.Thread(target=upload_second, args=(upload_client,))
        upload_thread.start()
        assert upload_stored.wait(10)
        delete_thread = threading.Thread(target=delete_first, args=(delete_client,))
        delete_thread.start()
        assert delete_lock_requested.wait(10)
        assert not delete_lock_acquired.wait(0.25)
        assert not delete_attempted.is_set()
        release_upload.set()
        upload_thread.join(10)
        delete_thread.join(10)

    assert not upload_thread.is_alive()
    assert not delete_thread.is_alive()
    assert delete_lock_acquired.is_set()
    assert len(upload_result) == 1
    assert len(delete_result) == 1
    assert not isinstance(upload_result[0], BaseException), upload_result[0]
    assert not isinstance(delete_result[0], BaseException), delete_result[0]
    assert upload_result[0].status_code == 201
    assert delete_result[0].status_code == 204
    assert document_storage.get_bytes(key) == content
    listed = api.teacher.get(f"/api/courses/{course.id}/documents").json()
    assert [item["original_filename"] for item in listed] == ["second.txt"]


def test_document_delete_requires_matching_csrf(
    api: ApiActors, course: CourseDto
) -> None:
    uploaded = api.teacher.post(
        f"/api/courses/{course.id}/documents",
        files={"file": ("notes.txt", b"content", "text/plain")},
    )
    assert uploaded.status_code == 201
    csrf = api.teacher.headers.pop("X-CSRF-Token")

    response = api.teacher.delete(
        f"/api/courses/{course.id}/documents/{uploaded.json()['id']}"
    )

    assert response.status_code == 403
    api.teacher.headers["X-CSRF-Token"] = csrf


def assert_no_internal_storage_fields(payload: dict[str, Any]) -> None:
    assert "storage_key" not in payload
    assert "path" not in payload
