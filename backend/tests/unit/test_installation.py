"""Static contract for the reproducible backend installation entrypoint."""

from pathlib import Path


def test_backend_install_entrypoint_consumes_constraints() -> None:
    makefile = (Path(__file__).parents[3] / "Makefile").read_text(encoding="utf-8")

    assert "install-backend:" in makefile
    assert (
        'python -m pip install -c backend/constraints.txt -e "backend[dev]"' in makefile
    )
