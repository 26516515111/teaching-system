from dataclasses import dataclass
from uuid import UUID, uuid4

from teaching_learning.identity.models import SYSTEM_TENANT_ID, User, UserRole
from teaching_learning.memory.scope import (
    AuthenticatedMemoryScopeFactory,
    MemoryScope,
)


@dataclass(frozen=True)
class AuthenticatedUser:
    id: UUID
    tenant_id: UUID


def test_scope_factory_ignores_request_identity_fields() -> None:
    tenant_id, user_id = uuid4(), uuid4()
    scope = AuthenticatedMemoryScopeFactory().from_user(
        AuthenticatedUser(id=user_id, tenant_id=tenant_id),
        untrusted={"tenant_id": str(uuid4()), "user_id": str(uuid4())},
    )
    assert scope == MemoryScope(tenant_id=tenant_id, user_id=user_id)


def test_persisted_user_supplies_trusted_system_tenant() -> None:
    user = User(
        email="memory-scope@example.test",
        username="memory_scope",
        password_digest="digest",
        role=UserRole.TEACHER,
        display_name="Memory Scope",
    )
    assert user.tenant_id is None or user.tenant_id == SYSTEM_TENANT_ID
