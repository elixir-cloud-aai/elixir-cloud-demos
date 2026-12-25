"""Tests for the Snakemake and WDL ports of the STEERS workflow steers_fastqc.

The checks of the files need nothing but Python. The checks with the engines
need Snakemake (the command ``snakemake``, or its path in ``SNAKEMAKE``) and
miniwdl (``miniwdl``, or ``MINIWDL``); without them they are skipped. CI runs
them in the job "Workflow test" (dependency group ``ports``). They run no
task: a Snakemake dry run and ``miniwdl check``.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
FOLDER = REPO_ROOT / "demos" / "steers-fastqc"
SNAKEFILE = FOLDER / "snakemake" / "Snakefile"
WDL = FOLDER / "wdl" / "steers_fastqc.wdl"
README = FOLDER / "README.md"
CATALOGUE = REPO_ROOT / "catalogue"
ENTRIES = {
    "SMK": (CATALOGUE / "snakemake" / "steers-test-fastqc-smk" / "1.0.0", SNAKEFILE),
    "WDL": (CATALOGUE / "wdl" / "steers-test-fastqc-wdl" / "1.0.0", WDL),
}
# Absolute, since the engines run in a temporary folder
SNAKEMAKE = os.environ.get("SNAKEMAKE") or shutil.which("snakemake")
SNAKEMAKE = os.path.abspath(SNAKEMAKE) if SNAKEMAKE else None
MINIWDL = os.environ.get("MINIWDL") or shutil.which("miniwdl")
MINIWDL = os.path.abspath(MINIWDL) if MINIWDL else None
# The images of the Nextflow workflow's processes (nf-core modules at
# scorreard/steers_test 254b8c4, with quay.io as the registry), by digest
IMAGES = {
    "quay.io/biocontainers/fastqc@sha256:"
    "e194048df39c3145d9b4e0a14f4da20b59d59250465b6f2a9cb698445fd45900",
    "community.wave.seqera.io/library/cutadapt@sha256:"
    "a24056df8beedf9242030606c0f05ca081aef344b2af56c550d3fca4f52c29b7",
    "quay.io/biocontainers/hifiasm@sha256:"
    "5dc4c88cabceb56445f44e785dae252e13fb8131e9bde54028bfb4102a3f424d",
    "quay.io/biocontainers/multiqc@sha256:"
    "78598f0c32b33da8221441677e5301089c28a67eeadd554d9c4a03f7b7ff1312",
}
# An image reference with a digest, with or without a tag
IMAGE = re.compile(
    r"[a-z0-9.-]+\.[a-z]+/[a-z0-9/._-]+(?::[\w.-]+)?@sha256:[0-9a-f]{64}"
)


def _read(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text())
    assert isinstance(data, dict)
    return data


def _engine(command: list[str], tmp_path: Path) -> subprocess.CompletedProcess[str]:
    """Run an engine in a temporary folder, with its caches there too."""
    env = {**os.environ, "XDG_CACHE_HOME": str(tmp_path / ".cache")}
    return subprocess.run(  # noqa: S603 - fixed arguments
        command, cwd=tmp_path, env=env, capture_output=True, text=True, check=False
    )


def _files(version: dict[str, Any], file_type: str) -> list[dict[str, Any]]:
    return [f for f in version["files"] if f["tool_file"]["file_type"] == file_type]


@pytest.mark.parametrize("descriptor_type", sorted(ENTRIES))
def test_catalogue_embeds_the_port(descriptor_type: str) -> None:
    """The catalogue's primary descriptor is the port, byte for byte."""
    folder, source = ENTRIES[descriptor_type]
    version = _read(folder / "version.json")
    (primary,) = _files(version, "PRIMARY_DESCRIPTOR")
    text = source.read_text()
    digest = hashlib.sha256(text.encode()).hexdigest()
    assert primary["tool_file"]["path"] == source.name
    assert primary["file_wrapper"]["content"] == text
    assert primary["file_wrapper"]["checksum"] == [
        {"type": "sha-256", "checksum": digest}
    ]
    schema = _read(folder / "ga4gh-io.schema.json")
    assert schema["x-ga4gh-workflow"]["checksum"] == [
        {"type": "sha-256", "checksum": digest}
    ]


@pytest.mark.parametrize("source", [SNAKEFILE, WDL], ids=["SMK", "WDL"])
def test_ports_use_the_nextflow_images_by_digest(source: Path) -> None:
    """Each port names exactly the four images, by digest and without a tag."""
    found = set(IMAGE.findall(source.read_text()))
    assert found == IMAGES


def test_ports_have_the_same_test_values() -> None:
    """Both catalogue entries run on the same values."""
    values = [_read(folder / "test-values.json") for folder, _ in ENTRIES.values()]
    assert values[0] == values[1]
    assert values[0]["hifiasm_args"] == "-f0"


def test_ports_name_the_same_port_version() -> None:
    """The version in the files is the catalogue's version id."""
    for folder, source in ENTRIES.values():
        assert f'"{folder.name}"' in source.read_text()


def test_readme_links_the_ports() -> None:
    """The README names both files."""
    text = README.read_text()
    assert "snakemake/Snakefile" in text
    assert "wdl/steers_fastqc.wdl" in text


@pytest.mark.skipif(SNAKEMAKE is None, reason="needs Snakemake")
def test_snakemake_dry_run_plans_the_four_jobs(tmp_path: Path) -> None:
    """With the test values, Snakemake plans the download and the four jobs."""
    values = _read(ENTRIES["SMK"][0] / "test-values.json")
    config = [f"{key}={value}" for key, value in values.items()]
    result = _engine(
        [str(SNAKEMAKE), "-s", str(SNAKEFILE), "-n", "--cores", "2", "--config"]
        + config,
        tmp_path,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    for rule in ("fetch_reads", "fastqc", "cutadapt", "hifiasm", "software_versions"):
        assert re.search(rf"^{rule}\s+1$", result.stdout, re.MULTILINE), rule


@pytest.mark.skipif(SNAKEMAKE is None, reason="needs Snakemake")
@pytest.mark.parametrize(
    "config",
    [
        [],
        ["input=ftp://example.org/x.fastq.gz"],
        ["input=https://example.org/x.fastq.gz", "id=a;b"],
        ["input=https://example.org/x.fastq.gz", "outdir=../x"],
        ["input=https://example.org/x.fastq.gz", "hifiasm_args=-f0;rm"],
        ["input=https://example.org/x.fastq.gz", "container_prefix=oras://"],
        ["input=https://example.org/x.fastq.gz", "max_cpus=0"],
    ],
    ids=["no-input", "ftp", "id", "outdir", "hifiasm-args", "prefix", "cpus"],
)
def test_snakemake_refuses_bad_config(tmp_path: Path, config: list[str]) -> None:
    """Values that would end up in paths or command lines are checked."""
    result = _engine(
        [str(SNAKEMAKE), "-s", str(SNAKEFILE), "-n", "--cores", "1"]
        + (["--config", *config] if config else []),
        tmp_path,
    )
    assert result.returncode != 0
    assert "config: " in result.stdout + result.stderr


@pytest.mark.skipif(MINIWDL is None, reason="needs miniwdl")
def test_wdl_passes_miniwdl_check(tmp_path: Path) -> None:
    """The WDL port parses and type-checks with miniwdl."""
    result = _engine([str(MINIWDL), "check", "--no-shellcheck", str(WDL)], tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    for task in ("fastqc", "cutadapt", "hifiasm", "software_versions"):
        assert f"call {task}" in result.stdout
