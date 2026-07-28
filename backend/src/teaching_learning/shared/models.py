"""Compatibility exports for shared SQLAlchemy model primitives."""

from teaching_learning.db import Base, UUIDTimestampMixin

__all__ = ["Base", "UUIDTimestampMixin"]
