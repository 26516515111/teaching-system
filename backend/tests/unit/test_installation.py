"""Static contract for the reproducible backend installation entrypoint."""

from pathlib import Path


def test_backend_install_entrypoint_consumes_constraints() -> None:
    makefile = (Path(__file__).parents[3] / "Makefile").read_text(encoding="utf-8")

    assert "install-backend:" in makefile
    assert (
        'python -m pip install -c backend/constraints.txt -e "backend[dev]"' in makefile
    )


def test_artifact_environment_locks_weasyprint_and_noto_font() -> None:
    root = Path(__file__).parents[3]
    environment = (root / "environment-artifacts.yml").read_text(encoding="utf-8")
    makefile = (root / "Makefile").read_text(encoding="utf-8")

    assert "- conda-forge" in environment
    assert "- nodefaults" in environment
    assert "weasyprint=66.0" in environment
    assert "font-ttf-noto-cjk=2.004=h77eed37_0" in environment
    assert "Open Font License" in environment
    assert "install-artifacts-env:" in makefile
    assert "conda env update --file environment-artifacts.yml --prune" in makefile
    assert (
        'python -m pip install -c backend/constraints.txt -e "backend[dev]"' in makefile
    )
