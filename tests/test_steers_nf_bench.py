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


def test_config_braces_are_balanced() -> None:
    """Every block is closed, so a partial edit can't hide behind the match."""
    code = re.sub(r"'[^']*'|\"[^\"]*\"", "", _code(CONFIG.read_text()))
    depth = 0
    for char in code:
        depth += {"{": 1, "}": -1}.get(char, 0)
        assert depth >= 0
    assert depth == 0


def test_config_turns_off_the_hifiasm_bloom_filter() -> None:
    """The ``HIFIASM`` process gets ``-f0`` and nothing else."""
    code = _code(CONFIG.read_text())
    match = re.search(
        r"withName:\s*(['\"])HIFIASM\1\s*\{\s*ext\.args\s*=\s*(['\"])([^'\"]*)\2\s*\}",
        code,
    )
    assert match is not None
    assert match.group(3) == "-f0"


def test_readme_url_points_at_the_config() -> None:
    """The folder in the usage example holds the config the workflows load."""
    prefix = (
        "https://raw.githubusercontent.com/elixir-cloud-aai/elixir-cloud-demos/"
        "<commit>/"
    )
    match = re.search(re.escape(prefix) + r"(\S+)", README.read_text())
    assert match is not None
    assert (REPO_ROOT / match.group(1) / "nfcore_custom.config").is_file()
