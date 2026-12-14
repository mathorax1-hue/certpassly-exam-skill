"""The runtime exposes the declared package version."""
from pathlib import Path
import tomllib

from certpassly import __version__


def test_version_metadata_matches_package():
    root = Path(__file__).resolve().parents[1]
    version = tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"]
    assert __version__ == version
