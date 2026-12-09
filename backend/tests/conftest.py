from pathlib import Path

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--test-env-file",
        type=Path,
        default=None,
        help="Explicit test dotenv file; omitted means TEST_POSTGRES_* environment only.",
    )
