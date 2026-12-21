"""Tests for the Nextflow config of the STEERS benchmark."""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
FOLDER = REPO_ROOT / "demos" / "steers-nf-bench"
CONFIG = FOLDER / "nfcore_custom.config"
README = FOLDER / "README.md"


def _code(text: str) -> str:
    """Drop Nextflow line comments, so that only settings are matched."""
    return "\n".join(line.split("//", 1)[0] for line in text.splitlines())


def test_config_has_the_name_the_workflows_load() -> None:
    """The workflows load ``<custom_config_base>/nfcore_custom.config``."""
    assert CONFIG.is_file()


def test_config_turns_off_the_hifiasm_bloom_filter() -> None:
    """The ``HIFIASM`` process gets ``-f0`` and nothing else."""
    code = _code(CONFIG.read_text())
    match = re.search(
        r"withName:\s*'HIFIASM'\s*\{\s*ext\.args\s*=\s*'([^']*)'\s*\}", code
    )
    assert match is not None
    assert match.group(1) == "-f0"


def test_readme_points_at_this_folder() -> None:
    """The usage example names the folder's path in the repository."""
    url = (
        "https://raw.githubusercontent.com/elixir-cloud-aai/elixir-cloud-demos/"
        "<commit>/demos/" + FOLDER.name
    )
    assert url in README.read_text()
