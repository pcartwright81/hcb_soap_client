"""Init file for tests."""

from pathlib import Path

TEST_DATA_DIR = Path(__file__).parent / "test_data"


def read_file(file_name: str) -> str:
    """Read a text file."""
    return (TEST_DATA_DIR / file_name).read_text(encoding="utf-8")
