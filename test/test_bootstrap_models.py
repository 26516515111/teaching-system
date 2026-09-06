"""White-box bootstrap contracts shared by API, worker, and seed entrypoints."""

from __future__ import annotations

from sqlalchemy.orm import configure_mappers


def test_seed_import_registers_every_referenced_model() -> None:
    """The seed entrypoint must configure every ORM relationship it can reach."""

    import teaching_learning.seed  # noqa: F401

    configure_mappers()
