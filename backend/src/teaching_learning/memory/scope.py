"""Authenticated identity scope for all memory operations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Protocol
from uuid import UUID


@dataclass(frozen=True)
class MemoryScope:
    """Server-authenticated tenant and user identity."""

    tenant_id: UUID
    user_id: UUID


class AuthenticatedIdentity(Protocol):
    """Minimum trusted identity exposed by authentication adapters."""

    id: UUID
    tenant_id: UUID


class AuthenticatedMemoryScopeFactory:
    """Create scopes only from trusted server-side identity objects."""

    def from_user(
        self,
        user: AuthenticatedIdentity,
        *,
        untrusted: Mapping[str, object] | None = None,
    ) -> MemoryScope:
        del untrusted
        return MemoryScope(tenant_id=user.tenant_id, user_id=user.id)
