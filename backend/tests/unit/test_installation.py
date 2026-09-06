"""Static contract for the reproducible backend installation entrypoint."""

from pathlib import Path


def test_local_entrypoint_reuses_teach_without_installing_packages() -> None:
    makefile = (Path(__file__).parents[3] / "Makefile").read_text(encoding="utf-8")

    assert "CONDA_ENV ?= Teach" in makefile
    assert "local-requirements:" in makefile
    assert "test-db: local-infra local-requirements" in makefile
    assert "python scripts/ensure_test_database.py" in makefile
    assert "test-db: export DATABASE_URL := $(TEST_DATABASE_URL)" in makefile
    assert "APP_DATABASE_URL ?= $(DATABASE_URL)" in makefile
    assert "test-db: export APP_DATABASE_URL := $(DATABASE_URL)" in makefile
    assert "python -m alembic -c backend/alembic.ini upgrade head" in makefile
    assert "conda run -n $(CONDA_ENV)" in makefile
    assert "install-backend:" not in makefile
    assert "python -m pip install" not in makefile


def test_artifact_checks_use_container_without_recreating_conda_env() -> None:
    root = Path(__file__).parents[3]
    environment = (root / "environment-artifacts.yml").read_text(encoding="utf-8")
    makefile = (root / "Makefile").read_text(encoding="utf-8")

    assert "- conda-forge" in environment
    assert "- nodefaults" in environment
    assert "weasyprint=66.0" in environment
    assert "font-ttf-noto-cjk=2.004=h77eed37_0" in environment
    assert "Open Font License" in environment
    assert "CONDA_ENV ?= Teach" in makefile
    assert "verify-artifacts:" in makefile
    assert "docker compose exec -T api python -c" in makefile
    assert "conda env create" not in makefile
    assert "conda env update" not in makefile
